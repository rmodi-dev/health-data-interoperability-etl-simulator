"""Read-only console pages (viewer+). Interactive triggers arrive in commit 3."""

from __future__ import annotations

import json
import uuid

from fastapi import APIRouter, HTTPException, Request

from hios.db.session import session_scope
from hios.web import queries
from hios.web.deps import render, require_user

router = APIRouter(prefix="/console")


def _factory(request: Request):
    return request.app.state.session_factory


@router.get("")
def dashboard(request: Request):
    require_user(request)
    with session_scope(_factory(request)) as session:
        counts = queries.layer_counts(session)
    return render(request, "console/dashboard.html", counts=counts)


@router.get("/summary")
def summary(request: Request):
    require_user(request)
    with session_scope(_factory(request)) as session:
        counts = queries.layer_counts(session)
        severities = queries.severity_counts(session)
    return render(request, "console/summary.html", counts=counts, severities=severities)


@router.get("/findings")
def findings(
    request: Request,
    rule: str | None = None,
    dimension: str | None = None,
    severity: str | None = None,
):
    require_user(request)
    with session_scope(_factory(request)) as session:
        rows = queries.findings_rows(session, rule=rule, dimension=dimension, severity=severity)
    return render(
        request,
        "console/findings.html",
        rows=rows,
        rule=rule or "",
        dimension=dimension or "",
        severity=severity or "",
    )


@router.get("/results")
def results(request: Request):
    require_user(request)
    with session_scope(_factory(request)) as session:
        rows = queries.results_rows(session)
    return render(request, "console/results.html", rows=rows)


@router.get("/results/{result_id}")
def result_lineage(request: Request, result_id: uuid.UUID):
    require_user(request)
    with session_scope(_factory(request)) as session:
        data = queries.lineage(session, result_id)
    if data is None:
        raise HTTPException(status_code=404, detail="result not found")
    return render(request, "console/lineage.html", data=data)


@router.get("/fhir")
def fhir_browse(request: Request, type: str = "Observation"):
    require_user(request)
    with session_scope(_factory(request)) as session:
        rows = queries.fhir_rows(session, type)
    return render(request, "console/fhir.html", rows=rows, rtype=type)


@router.get("/fhir/{rtype}/{logical_id}")
def fhir_detail(request: Request, rtype: str, logical_id: str):
    require_user(request)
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
