"""Read-only console pages (viewer+). Unauthenticated page loads redirect to /login."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, HTTPException, Request, Response

from hios.config import Settings
from hios.db.session import session_scope
from hios.web import dagster, health, queries
from hios.web.deps import (
    TOOL_LABELS,
    TOOL_REMEDY,
    current_user,
    login_redirect,
    render,
    session_factory,
    tool_links,
)
from hios.web.runs import fetch_runs
from hios.web.settings import WebSettings

router = APIRouter(prefix="/console")

# Health rows for operator tools are shown only to roles that can open them.
# These minimums mirror routes_proxy: dagster is operator+, prometheus is admin.
_TOOL_MIN_ROLE = {"dagster": "operator", "prometheus": "admin"}
_ROLE_RANK = {"viewer": 0, "operator": 1, "admin": 2}


def _factory(request: Request):
    return session_factory(request)


def _signed_in(request: Request) -> bool:
    return current_user(request) is not None


def _run_context(run_id: str) -> dict:
    """Run state plus a log tail; polling continues unless the run is terminal."""
    state = dagster.fetch_run(run_id)
    logs = (
        dagster.fetch_logs(run_id) if state["run"] is not None else {"logs": [], "truncated": False}
    )
    run = state["run"]
    poll = not state["not_found"] and not (run is not None and run["terminal"])
    return {
        "run_id": run_id,
        "run": run,
        "error": state["error"],
        "logs": logs["logs"],
        "truncated": logs["truncated"],
        "poll": poll,
    }


def _health_context(request: Request) -> dict:
    settings = Settings()
    web = WebSettings()
    report = health.run_checks(
        _factory(request),
        mllp_host=settings.mllp_host,
        mllp_port=settings.mllp_port,
        astm_host=settings.astm_host,
        astm_port=settings.astm_port,
        dagster_url=web.dagster_graphql_url,
        prometheus_url=web.prometheus_upstream_url,
    )
    user = current_user(request)
    rank = _ROLE_RANK.get(user.role, -1) if user is not None else -1
    report["checks"] = [
        c
        for c in report["checks"]
        if c["name"] not in _TOOL_MIN_ROLE or rank >= _ROLE_RANK[_TOOL_MIN_ROLE[c["name"]]]
    ]
    report["all_ok"] = all(c["ok"] for c in report["checks"])
    return report


@router.get("")
def dashboard(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        counts = queries.layer_counts(session)
        channels = queries.channel_counts(session)
    return render(request, "console/dashboard.html", counts=counts, channels=channels)


@router.get("/summary")
def summary(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        counts = queries.layer_counts(session)
        severities = queries.severity_counts(session)
        channels = queries.channel_counts(session)
    return render(
        request,
        "console/summary.html",
        counts=counts,
        severities=severities,
        channels=channels,
    )


@router.get("/health")
def health_page(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    return render(request, "console/health.html", **_health_context(request))


@router.get("/health/status")
def health_status(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    return render(request, "console/health_status.html", **_health_context(request))


@router.get("/runs")
def runs(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    history = fetch_runs()
    with session_scope(_factory(request)) as session:
        protocols = queries.run_protocols(session)
    for run in history["runs"]:
        run["channel"] = protocols.get(run["run_id"], "—")
    return render(request, "console/runs.html", **history)


@router.get("/runs/{run_id}")
def run_detail(request: Request, run_id: str):
    if not _signed_in(request):
        return login_redirect(request)
    context = _run_context(run_id)
    if context["run"] is None and context["error"] == "invalid run id":
        raise HTTPException(status_code=404, detail="run not found")
    state = dagster.fetch_run(run_id)
    if state["not_found"]:
        raise HTTPException(status_code=404, detail="run not found")
    return render(request, "console/run_detail.html", **context)


@router.get("/runs/{run_id}/status")
def run_status(request: Request, run_id: str):
    if not _signed_in(request):
        return login_redirect(request)
    return render(request, "console/run_panel.html", **_run_context(run_id))


@router.get("/findings")
def findings(
    request: Request,
    rule: str | None = None,
    dimension: str | None = None,
    severity: str | None = None,
):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        rows = queries.findings_rows(session, rule=rule, dimension=dimension, severity=severity)
        facets = queries.findings_facets(session)
    return render(
        request,
        "console/findings.html",
        rows=rows,
        facets=facets,
        rule=rule or "",
        dimension=dimension or "",
        severity=severity or "",
    )


@router.get("/results")
def results(request: Request):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        rows = queries.results_rows(session)
    return render(request, "console/results.html", rows=rows)


@router.get("/results/{result_id}")
def result_lineage(request: Request, result_id: uuid.UUID):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        data = queries.lineage(session, result_id)
    if data is None:
        raise HTTPException(status_code=404, detail="result not found")
    return render(request, "console/lineage.html", data=data)


@router.get("/fhir")
def fhir_browse(request: Request, type: str = "Observation"):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        rows = queries.fhir_rows(session, type)
    return render(request, "console/fhir.html", rows=rows, rtype=type)


@router.get("/fhir/{rtype}/{logical_id}")
def fhir_detail(request: Request, rtype: str, logical_id: str):
    if not _signed_in(request):
        return login_redirect(request)
    with session_scope(_factory(request)) as session:
        data = queries.fhir_one(session, rtype, logical_id)
    if data is None:
        raise HTTPException(status_code=404, detail="resource not found")
    return render(
        request,
        "console/fhir_detail.html",
        data=data,
        payload_json=json.dumps(data["payload"], indent=2, sort_keys=True),
    )


_TOOL_LABELS = TOOL_LABELS
_TOOL_REMEDY = TOOL_REMEDY


def _probe_tool(key: str) -> dict[str, object]:
    """One live probe for a single operator tool."""
    web = WebSettings()
    if key == "dagster":
        return health.check_dagster(web.dagster_graphql_url)
    return health.check_prometheus(web.prometheus_upstream_url)


def _tool_status(request: Request) -> list[dict[str, object]]:
    """Probe only the tools this role may open; a viewer triggers no probes."""
    links = tool_links(current_user(request))
    tools: list[dict[str, object]] = []
    for key, url in links.items():
        if not url:
            continue
        tools.append(
            {
                "key": key,
                "label": _TOOL_LABELS[key],
                "url": url,
                "ok": _probe_tool(key)["ok"],
            }
        )
    return tools


@router.get("/tools")
def tools_fragment(request: Request):
    """Sidebar fragment: a reachable tool links out; a dead one offers an alert."""
    if not _signed_in(request):
        return login_redirect(request)
    return render(request, "console/tools.html", tools=_tool_status(request))


@router.get("/tools/alert/clear")
def tool_alert_clear(request: Request):
    """Empty 200, not 204: htmx does not swap 204, so the alert would never clear."""
    if not _signed_in(request):
        return login_redirect(request)
    return Response(content="", status_code=200)


@router.get("/tools/{key}/alert")
def tool_alert(request: Request, key: str):
    if not _signed_in(request):
        return login_redirect(request)
    if key not in _TOOL_LABELS:
        raise HTTPException(status_code=404, detail="unknown tool")
    if _probe_tool(key)["ok"]:
        # Empty 200 under outerHTML removes the alert and stops its poll.
        return Response(content="", status_code=200)
    return render(
        request,
        "console/tool_alert.html",
        label=_TOOL_LABELS[key],
        key=key,
        remedy=_TOOL_REMEDY[key],
    )
