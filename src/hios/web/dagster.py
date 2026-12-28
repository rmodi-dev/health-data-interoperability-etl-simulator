"""Dagster GraphQL client: launch the feed job, read run state and a log tail.

Schema facts verified by introspection against the lab instance (dg dev):
  launchRun(executionParams: ExecutionParams!) -> LaunchRunResult union
  JobOrPipelineSelector requires repositoryName and repositoryLocationName
  runOrError(runId) -> Run | RunNotFoundError | PythonError
  logsForRun(runId, afterCursor, limit) -> EventConnection | RunNotFoundError | PythonError
  EventConnection.events is [DagsterRunEvent!]!; MessageEvent is an interface
  implemented by every message-bearing event, so one inline fragment covers them.

runId is inlined as a validated string literal: introspection does not pin the
argument's scalar type (ID vs String), and a literal coerces to either. Values
never reach a query unvalidated.

Parsers are pure so they are unit-testable without a server.
"""

from __future__ import annotations

import re
from typing import Any

import httpx2

from hios.web.settings import WebSettings

TERMINAL_STATUSES = frozenset({"SUCCESS", "FAILURE", "CANCELED"})
RUN_ID_PATTERN = re.compile(r"[0-9a-fA-F-]{8,64}")
LOG_WINDOW = 500
LOG_TAIL = 20

LAUNCH_MUTATION = """
mutation Launch($params: ExecutionParams!) {
  launchRun(executionParams: $params) {
    __typename
    ... on LaunchRunSuccess { run { runId status } }
    ... on RunConfigValidationInvalid { pipelineName }
    ... on PipelineNotFoundError { message }
    ... on RunConflict { message }
    ... on UnauthorizedError { message }
    ... on PythonError { message }
  }
}
"""

_RUN_BODY = """
runOrError(runId: %s) {
  __typename
  ... on Run {
    runId
    status
    jobName
    stats {
      __typename
      ... on RunStatsSnapshot { stepsSucceeded stepsFailed materializations }
    }
  }
  ... on RunNotFoundError { message }
  ... on PythonError { message }
}
"""

_LOGS_BODY = """
logsForRun(runId: %s, limit: %d) {
  __typename
  ... on EventConnection {
    events { __typename ... on MessageEvent { message level timestamp stepKey } }
    cursor
    hasMore
  }
  ... on RunNotFoundError { message }
  ... on PythonError { message }
}
"""


def run_id_literal(run_id: str) -> str:
    """Quote a run id for inlining, or refuse anything that is not id-shaped."""
    if not RUN_ID_PATTERN.fullmatch(run_id):
        raise ValueError("invalid run id")
    return '"' + run_id + '"'


def _first_error(payload: dict[str, Any]) -> str | None:
    errors = payload.get("errors") or []
    return errors[0].get("message", "GraphQL error") if errors else None


def parse_launch(payload: dict[str, Any]) -> dict[str, Any]:
    top = _first_error(payload)
    if top:
        return {"ok": False, "run_id": None, "status": None, "error": top}
    node = (payload.get("data") or {}).get("launchRun") or {}
    kind = node.get("__typename")
    if kind == "LaunchRunSuccess":
        run = node.get("run") or {}
        run_id = run.get("runId")
        if run_id:
            return {"ok": True, "run_id": run_id, "status": run.get("status"), "error": None}
        return {
            "ok": False,
            "run_id": None,
            "status": None,
            "error": "Dagster accepted the launch but returned no run id.",
        }
    if kind == "RunConfigValidationInvalid":
        job = node.get("pipelineName") or "the job"
        return {
            "ok": False,
            "run_id": None,
            "status": None,
            "error": (
                f"Dagster rejected the run configuration for {job}. "
                "Check the op config in the Dagster UI."
            ),
        }
    return {
        "ok": False,
        "run_id": None,
        "status": None,
        "error": node.get("message") or f"Dagster returned {kind or 'an empty response'}.",
    }


def parse_run(payload: dict[str, Any]) -> dict[str, Any]:
    top = _first_error(payload)
    if top:
        return {"available": False, "not_found": False, "error": top, "run": None}
    node = (payload.get("data") or {}).get("runOrError") or {}
    kind = node.get("__typename")
    if kind == "Run":
        stats = node.get("stats") or {}
        has_stats = stats.get("__typename") == "RunStatsSnapshot"
        status = node.get("status")
        return {
            "available": True,
            "not_found": False,
            "error": None,
            "run": {
                "run_id": node.get("runId"),
                "status": status,
                "job": node.get("jobName"),
                "has_stats": has_stats,
                "steps_succeeded": stats.get("stepsSucceeded") if has_stats else None,
                "steps_failed": stats.get("stepsFailed") if has_stats else None,
                "materializations": stats.get("materializations") if has_stats else None,
                "terminal": status in TERMINAL_STATUSES,
            },
        }
    if kind == "RunNotFoundError":
        return {
            "available": True,
            "not_found": True,
            "error": node.get("message") or "run not found",
            "run": None,
        }
    return {
        "available": False,
        "not_found": False,
        "error": node.get("message") or "unexpected response",
        "run": None,
    }


def parse_logs(payload: dict[str, Any], tail: int = LOG_TAIL) -> dict[str, Any]:
    top = _first_error(payload)
    if top:
        return {"available": False, "error": top, "logs": [], "truncated": False}
    node = (payload.get("data") or {}).get("logsForRun") or {}
    kind = node.get("__typename")
    if kind != "EventConnection":
        return {
            "available": kind == "RunNotFoundError",
            "error": node.get("message") or "unexpected response",
            "logs": [],
            "truncated": False,
        }
    lines = [
        {
            "level": e.get("level"),
            "message": e.get("message"),
            "timestamp": e.get("timestamp"),
            "step_key": e.get("stepKey"),
        }
        for e in (node.get("events") or [])
        if e.get("message")
    ]
    return {
        "available": True,
        "error": None,
        "logs": lines[-tail:],
        "truncated": len(lines) > tail or bool(node.get("hasMore")),
    }


def _post(query: str, variables: dict[str, Any] | None = None) -> dict[str, Any]:
    settings = WebSettings()
    with httpx2.Client(timeout=10.0) as client:
        resp = client.post(
            settings.dagster_graphql_url,
            json={"query": query, "variables": variables or {}},
        )
        resp.raise_for_status()
        return resp.json()


def launch_feed_run(
    *, count: int, seed: int, malformed_ratio: float, protocol: str = "hl7"
) -> dict[str, Any]:
    """Launch simulate_feed_job with the operator's parameters as op config."""
    settings = WebSettings()
    params = {
        "selector": {
            "jobName": settings.dagster_job_name,
            "repositoryName": settings.dagster_repository_name,
            "repositoryLocationName": settings.dagster_location_name,
        },
        "runConfigData": {
            "ops": {
                "simulate_feed": {
                    "config": {
                        "count": count,
                        "seed": seed,
                        "malformed_ratio": malformed_ratio,
                        "protocol": protocol,
                    }
                }
            }
        },
    }
    try:
        return parse_launch(_post(LAUNCH_MUTATION, {"params": params}))
    except Exception as exc:  # noqa: BLE001 - any transport failure is a degraded state
        return {"ok": False, "run_id": None, "status": None, "error": f"Dagster unreachable: {exc}"}


def fetch_run(run_id: str) -> dict[str, Any]:
    try:
        literal = run_id_literal(run_id)
    except ValueError:
        return {"available": True, "not_found": True, "error": "invalid run id", "run": None}
    try:
        return parse_run(_post("query { " + (_RUN_BODY % literal) + " }"))
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "not_found": False, "error": str(exc), "run": None}


def fetch_logs(run_id: str) -> dict[str, Any]:
    try:
        literal = run_id_literal(run_id)
    except ValueError:
        return {"available": True, "error": "invalid run id", "logs": [], "truncated": False}
    try:
        query = "query { " + (_LOGS_BODY % (literal, LOG_WINDOW)) + " }"
        return parse_logs(_post(query))
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "error": str(exc), "logs": [], "truncated": False}
