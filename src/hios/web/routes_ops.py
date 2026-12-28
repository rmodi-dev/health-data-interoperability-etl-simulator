"""Operator actions: launch a Dagster feed run, and refresh the pipeline in place."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from hios.auth.service import record_audit
from hios.core.promote import promote_passed
from hios.db.session import session_scope
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.web import dagster
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/console")

MAX_COUNT = 500


def _factory(request: Request):
    return session_factory(request)


def _panel(
    request: Request,
    *,
    error: str | None = None,
    run_id: str = "",
    run: dict | None = None,
    logs: list | None = None,
    truncated: bool = False,
    poll: bool = False,
    status_code: int = 200,
):
    return render(
        request,
        "console/run_panel.html",
        error=error,
        run_id=run_id,
        run=run,
        logs=logs or [],
        truncated=truncated,
        poll=poll,
        status_code=status_code,
    )


@router.get("/simulator")
def simulator_page(request: Request):
    """Operator workbench: kept off the dashboard so reads and writes are separate."""
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    require_role(request, "operator")
    return render(request, "console/simulator.html", max_count=MAX_COUNT)


@router.post("/runs")
def create_run(
    request: Request,
    count: int = Form(10),
    seed: int = Form(42),
    malformed_ratio: float = Form(0.1),
    protocol: str = Form("hl7"),
    csrf_token: str = Form(""),
):
    """Launch simulate_feed_job in Dagster; the fragment polls its progress."""
    user = require_role(request, "operator")
    if not validate_csrf(request, csrf_token):
        return _panel(request, error="Invalid CSRF token.", status_code=403)
    problems: list[str] = []
    if not 1 <= count <= MAX_COUNT:
        problems.append(f"count: must be between 1 and {MAX_COUNT}.")
    if not 0.0 <= malformed_ratio <= 1.0:
        problems.append("malformed_ratio: must be between 0 and 1.")
    if protocol not in {"hl7", "astm"}:
        problems.append("protocol: choose hl7 or astm.")
    if problems:
        return _panel(request, error=" ".join(problems), status_code=422)

    outcome = dagster.launch_feed_run(
        count=count, seed=seed, malformed_ratio=malformed_ratio, protocol=protocol
    )
    if not outcome["ok"]:
        return _panel(request, error=outcome["error"], status_code=502)
    run_id = outcome["run_id"]
    state = dagster.fetch_run(run_id)
    with session_scope(_factory(request)) as session:
        record_audit(
            session,
            user.id,
            "simulator_run",
            f"count={count} seed={seed} protocol={protocol} run_id={run_id}",
        )
    return _panel(request, run_id=run_id, run=state["run"], poll=True)


@router.post("/refresh")
def refresh(request: Request, csrf_token: str = Form("")):
    user = require_role(request, "operator")
    if not validate_csrf(request, csrf_token):
        return render(
            request, "console/refresh_result.html", error="Invalid CSRF token.", status_code=403
        )
    with session_scope(_factory(request)) as session:
        gated = gate_pending(session)
        curated = promote_passed(session)
        published = publish_core(session)
        record_audit(session, user.id, "pipeline_refresh")
    return render(
        request,
        "console/refresh_result.html",
        error=None,
        gated=gated,
        curated=curated,
        published=published,
    )
