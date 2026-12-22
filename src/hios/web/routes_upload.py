"""Operator upload: an HL7 file lands, stages and gates through the MLLP path."""

from __future__ import annotations

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from hios.auth.service import record_audit
from hios.config import Settings
from hios.db.models import IngestMessage, StagedLabResult
from hios.db.session import session_scope
from hios.dq.gate import gate_pending
from hios.ingest.hl7file import split_messages
from hios.ingest.mllp import MllpFramingError, parse_msh_fields
from hios.simulator.client import send_batch_async
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/console")

MAX_BYTES = 1024 * 1024
MAX_MESSAGES = 500

# Module-level FieldInfo so parameter defaults are names, not function calls
# (ruff B008). FastAPI introspects the FieldInfo object at route-registration time.
_FILE_FIELD = File(...)


def _factory(request: Request):
    return session_factory(request)


def _error(request: Request, message: str, status_code: int = 422):
    return render(request, "console/upload_result.html", error=message, status_code=status_code)


def _count_existing(session, pairs: set[tuple[str, str]]) -> int:
    """How many of the uploaded natural keys already landed before this send.

    ACK AA counts acceptances, not creations: the listener answers AA for
    re-deliveries too. Created-vs-existing must come from the database.
    """
    if not pairs:
        return 0
    control_ids = {control for _source, control in pairs}
    rows = session.execute(
        select(IngestMessage.source_system, IngestMessage.external_control_id).where(
            IngestMessage.channel == "hl7_mllp",
            IngestMessage.external_control_id.in_(control_ids),
        )
    ).all()
    return sum(1 for row in rows if (row.source_system, row.external_control_id) in pairs)


def _summarise(session, pairs: set[tuple[str, str]]) -> dict[str, int]:
    """Counts scoped to the uploaded messages (not the whole database)."""
    control_ids = {control for _source, control in pairs}
    rows = (
        session.execute(
            select(IngestMessage).where(
                IngestMessage.channel == "hl7_mllp",
                IngestMessage.external_control_id.in_(control_ids),
            )
        )
        .scalars()
        .all()
    )
    messages = [m for m in rows if (m.source_system, m.external_control_id) in pairs]
    ids = [m.id for m in messages]
    staged = (
        session.execute(select(StagedLabResult).where(StagedLabResult.raw_message_id.in_(ids)))
        .scalars()
        .all()
        if ids
        else []
    )
    return {
        "landed": len(messages),
        "parse_failed": sum(1 for m in messages if m.ingest_status == "parse_failed"),
        "staged": len(staged),
        "quarantined": sum(1 for s in staged if s.dqa_disposition == "quarantined"),
    }


@router.get("/upload")
def upload_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    require_role(request, "operator")
    return render(request, "console/upload.html", max_bytes=MAX_BYTES, max_messages=MAX_MESSAGES)


@router.post("/upload")
async def upload_submit(
    request: Request,
    file: UploadFile = _FILE_FIELD,
    csrf_token: str = Form(""),
):
    user = require_role(request, "operator")
    if not validate_csrf(request, csrf_token):
        return _error(request, "Invalid CSRF token.", status_code=403)
    raw = await file.read()
    if not raw:
        return _error(request, "file: the upload is empty.")
    if len(raw) > MAX_BYTES:
        return _error(request, f"file: exceeds the {MAX_BYTES // 1024} KiB limit.")
    text = raw.decode("utf-8", errors="replace")
    try:
        messages = split_messages(text, max_messages=MAX_MESSAGES)
    except ValueError as exc:
        return _error(request, str(exc))

    pairs: set[tuple[str, str]] = set()
    rejected = 0
    for message in messages:
        try:
            msh = parse_msh_fields(message.encode("ascii", errors="replace"))
            pairs.add((msh.sending_app, msh.control_id))
        except MllpFramingError:
            rejected += 1

    settings = Settings()

    with session_scope(_factory(request)) as session:
        pre_existing = _count_existing(session, pairs)
    # This route runs on the server's event loop: await the coroutine directly.
    counts = await send_batch_async(messages, settings.mllp_host, settings.mllp_port)
    with session_scope(_factory(request)) as session:
        gate = gate_pending(session)
        summary = _summarise(session, pairs)
        record_audit(
            session,
            user.id,
            "file_upload",
            f"name={file.filename} messages={len(messages)} landed={summary['landed']}",
        )

    return render(
        request,
        "console/upload_result.html",
        error=None,
        filename=file.filename or "upload.hl7",
        messages=len(messages),
        rejected=rejected,
        counts=counts,
        summary=summary,
        gate=gate,
        new_landed=max(0, summary["landed"] - pre_existing),
    )
