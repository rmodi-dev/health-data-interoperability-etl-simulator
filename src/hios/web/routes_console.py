"""Console pages: dashboard, simulator, findings, lineage, FHIR browse."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from hios.config import Settings
from hios.db.models import (
    DqaFinding,
    FhirResource,
    IngestMessage,
    LabResult,
    StagedLabResult,
)
from hios.db.session import session_scope
from hios.simulator.client import send_batch
from hios.simulator.generator import generate_batch
from hios.web.deps import current_user, render

router = APIRouter(prefix="/console")


def _login_redirect(request: Request) -> RedirectResponse:
    return RedirectResponse("/login", status_code=303)


@router.get("/")
def console_dashboard(request: Request):
    if current_user(request) is None:
        return _login_redirect(request)
    sf = request.app.state.session_factory
    with session_scope(sf) as session:
        raw_count = session.execute(select(func.count()).select_from(IngestMessage)).scalar_one()
        stg_count = session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
        core_count = session.execute(select(func.count()).select_from(LabResult)).scalar_one()
        fhir_count = session.execute(select(func.count()).select_from(FhirResource)).scalar_one()
    return render(
        request,
        "console/dashboard.html",
        raw_count=raw_count,
        stg_count=stg_count,
        core_count=core_count,
        fhir_count=fhir_count,
    )


@router.get("/simulator")
def simulator_form(request: Request):
    if current_user(request) is None:
        return _login_redirect(request)
    return render(request, "console/simulator.html")


@router.post("/simulator/run")
def simulator_run(request: Request):
    if current_user(request) is None:
        return _login_redirect(request)
    batch = generate_batch(10, 42, 0.1)
    malformed = sum(1 for m in batch if m.kind != "normal")
    settings = Settings()
    try:
        acks = send_batch([m.payload for m in batch], settings.mllp_host, settings.mllp_port)
    except OSError as exc:
        return render(
            request,
            "console/simulator_result.html",
            status_code=502,
            result={
                "generated": len(batch),
                "malformed": malformed,
                "landed": 0,
                "ack_aa": 0,
                "ack_ae": 0,
                "error": f"listener unreachable: {exc}",
            },
        )
    return render(
        request,
        "console/simulator_result.html",
        result={
            "generated": len(batch),
            "malformed": malformed,
            "landed": acks["aa"],
            "ack_aa": acks["aa"],
            "ack_ae": acks["ae"],
        },
    )


@router.get("/findings")
def findings_list(request: Request):
    if current_user(request) is None:
        return _login_redirect(request)
    sf = request.app.state.session_factory
    with session_scope(sf) as session:
        findings = (
            session.execute(
                select(DqaFinding).order_by(DqaFinding.rule_code, DqaFinding.severity).limit(50)
            )
            .scalars()
            .all()
        )
    return render(request, "console/findings.html", findings=findings)


@router.get("/lineage/{message_id}")
def lineage_trace(request: Request, message_id: str):
    if current_user(request) is None:
        return _login_redirect(request)
    sf = request.app.state.session_factory
    with session_scope(sf) as session:
        raw = session.get(IngestMessage, uuid.UUID(message_id))
        if raw is None:
            return render(request, "console/lineage_not_found.html", message_id=message_id)
        stg_rows = (
            session.execute(select(StagedLabResult).where(StagedLabResult.raw_message_id == raw.id))
            .scalars()
            .all()
        )
        core_rows = []
        for stg in stg_rows:
            core = session.execute(
                select(LabResult).where(LabResult.staged_result_id == stg.id)
            ).scalar_one_or_none()
            if core is not None:
                core_rows.append(core)
    return render(request, "console/lineage.html", raw=raw, stg_rows=stg_rows, core_rows=core_rows)


@router.get("/fhir")
def fhir_browse(request: Request):
    if current_user(request) is None:
        return _login_redirect(request)
    sf = request.app.state.session_factory
    with session_scope(sf) as session:
        resources = (
            session.execute(
                select(FhirResource).order_by(FhirResource.resource_type, FhirResource.logical_id)
            )
            .scalars()
            .all()
        )
    return render(request, "console/fhir_browse.html", resources=resources)
