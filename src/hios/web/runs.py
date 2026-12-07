"""Read Dagster run history over its GraphQL API (no storage coupling)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import httpx2

from hios.web.settings import WebSettings

RUNS_QUERY = """
query Runs($limit: Int!) {
  runsOrError(limit: $limit) {
    __typename
    ... on Runs {
      results { runId status pipelineName startTime endTime }
    }
    ... on PythonError { message }
  }
}
"""


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, UTC).isoformat() if ts else None


def parse_runs(payload: dict[str, Any]) -> dict[str, Any]:
    node = payload.get("data", {}).get("runsOrError") or {}
    if node.get("__typename") != "Runs":
        return {"available": False, "error": node.get("message", "unexpected response"), "runs": []}
    runs = [
        {
            "run_id": r["runId"],
            "status": r["status"],
            "job": r["pipelineName"],
            "start": _iso(r.get("startTime")),
            "end": _iso(r.get("endTime")),
        }
        for r in node.get("results", [])
    ]
    return {"available": True, "error": None, "runs": runs}


def fetch_runs(limit: int = 20) -> dict[str, Any]:
    settings = WebSettings()
    try:
        with httpx2.Client(timeout=5.0) as client:
            resp = client.post(
                settings.dagster_graphql_url,
                json={"query": RUNS_QUERY, "variables": {"limit": limit}},
            )
            resp.raise_for_status()
            return parse_runs(resp.json())
    except Exception as exc:  # noqa: BLE001 - surface any transport failure as unavailable
        return {"available": False, "error": str(exc), "runs": []}
