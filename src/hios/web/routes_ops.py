"""Operator actions: synthetic feed trigger and manual pipeline refresh (htmx fragments)."""

from __future__ import annotations

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from hios.auth.service import record_audit
from hios.config import Settings
from hios.core.promote import promote_passed
from hios.db.session import session_scope
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.simulator.client import send_batch
from hios.simulator.generator import generate_batch
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/console")

MAX_COUNT = 500


def _factory(request: Request):
    return session_factory(request)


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
    csrf_token: str = Form(""),
):
    user = require_role(request, "operator")
    if not validate_csrf(request, csrf_token):
        return render(
            request, "console/simulator_result.html", error="Invalid CSRF token.", status_code=403
        )
    problems: list[str] = []
    if not 1 <= count <= MAX_COUNT:
        problems.append(f"count: must be between 1 and {MAX_COUNT}.")
    if not 0.0 <= malformed_ratio <= 1.0:
        problems.append("malformed_ratio: must be between 0 and 1.")
    if problems:
        return render(
            request,
            "console/simulator_result.html",
            error=" ".join(problems),
            status_code=422,
        )
    settings = Settings()
    batch = generate_batch(count, seed, malformed_ratio)
    counts = send_batch([m.payload for m in batch], settings.mllp_host, settings.mllp_port)
    with session_scope(_factory(request)) as session:
        record_audit(session, user.id, "simulator_feed", f"count={count} seed={seed}")
    return render(
        request,
        "console/simulator_result.html",
        error=None,
        generated=len(batch),
        counts=counts,
    )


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
