"""Authenticated, read-only FHIR R4B REST facade (ADR 0005).

Anonymous callers receive a 401 OperationOutcome rather than an HTML redirect:
this is an API, not a page. Reads and searches are audited against the account.
"""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from hios.auth.service import record_audit
from hios.db.session import session_scope
from hios.web.deps import current_user, session_factory
from hios.web.fhir_api import (
    DEFAULT_COUNT,
    FHIR_MEDIA_TYPE,
    MAX_COUNT,
    SUPPORTED_TYPES,
    capability_statement,
    operation_outcome,
    read_resource,
    search_bundle,
    search_params_for,
    search_resources,
)
from hios.web.settings import WebSettings

router = APIRouter(prefix="/fhir")


def _json(content: dict, status_code: int = 200) -> JSONResponse:
    return JSONResponse(content=content, status_code=status_code, media_type=FHIR_MEDIA_TYPE)


def _unauthorized() -> JSONResponse:
    return _json(operation_outcome("error", "login", "Sign in to read this FHIR endpoint."), 401)


def _base_url(request: Request) -> str:
    settings = WebSettings()
    return (settings.public_base_url or str(request.base_url)).rstrip("/")


@router.get("/metadata")
def metadata(request: Request):
    user = current_user(request)
    if user is None:
        return _unauthorized()
    with session_scope(session_factory(request)) as session:
        record_audit(session, user.id, "fhir_metadata", "capability statement read")
    return _json(capability_statement(_base_url(request)))


@router.get("/{rtype}")
def search(request: Request, rtype: str):
    user = current_user(request)
    if user is None:
        return _unauthorized()
    if rtype not in SUPPORTED_TYPES:
        return _json(
            operation_outcome("error", "not-supported", f"Unsupported resource type {rtype}."),
            404,
        )
    allowed = search_params_for(rtype)
    unknown = sorted(key for key in request.query_params if key not in allowed)
    if unknown:
        return _json(
            operation_outcome(
                "error",
                "not-supported",
                f"Unsupported search parameter(s): {', '.join(unknown)}. "
                f"Supported: {', '.join(allowed)}.",
            ),
            400,
        )
    raw_count = request.query_params.get("_count", str(DEFAULT_COUNT))
    try:
        count = int(raw_count)
    except ValueError:
        return _json(operation_outcome("error", "invalid", "_count must be an integer."), 400)
    if not 1 <= count <= MAX_COUNT:
        return _json(operation_outcome("error", "invalid", f"_count must be 1..{MAX_COUNT}."), 400)
    patient = request.query_params.get("patient")
    identifier = request.query_params.get("identifier")
    with session_scope(session_factory(request)) as session:
        payloads = search_resources(
            session, rtype, patient=patient, identifier=identifier, count=count
        )
        record_audit(
            session,
            user.id,
            "fhir_search",
            f"type={rtype} count={count} returned={len(payloads)}",
        )
    return _json(search_bundle(rtype, payloads, _base_url(request)))


@router.get("/{rtype}/{logical_id}")
def read(request: Request, rtype: str, logical_id: str):
    user = current_user(request)
    if user is None:
        return _unauthorized()
    if rtype not in SUPPORTED_TYPES:
        return _json(
            operation_outcome("error", "not-supported", f"Unsupported resource type {rtype}."),
            404,
        )
    with session_scope(session_factory(request)) as session:
        payload = read_resource(session, rtype, logical_id)
        if payload is None:
            return _json(
                operation_outcome("error", "not-found", f"{rtype}/{logical_id} is not published."),
                404,
            )
        record_audit(session, user.id, "fhir_read", f"type={rtype} id={logical_id}")
    return _json(payload)
