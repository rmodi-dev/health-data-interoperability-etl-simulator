"""Operator upload: an HL7 or ASTM file lands, stages and gates.

The protocol is detected from the first record, not declared by the operator:
HL7 v2 ER7 begins with MSH|, ASTM E1394 with H|, and those prefixes are disjoint.
HL7 goes to the MLLP listener on the hl7_mllp channel, ASTM to the E1381 listener
on lis2a2, and every count is scoped to that channel so the two corpora never mix.
"""

from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import RedirectResponse
from sqlalchemy import select

from hios.auth.service import record_audit
from hios.config import Settings
from hios.db.models import DqaFinding, IngestMessage, StagedLabResult
from hios.db.session import session_scope
from hios.dq.gate import gate_pending
from hios.ingest.astm import AstmFramingError, parse_header
from hios.ingest.astmfile import split_messages as split_astm_messages
from hios.ingest.detect import detect_protocol
from hios.ingest.hl7file import split_messages
from hios.ingest.mllp import MllpFramingError, parse_msh_fields
from hios.replay import CASES, load_fixture
from hios.simulator.astm_client import send_astm_batch_async
from hios.simulator.client import send_batch_async
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/console")

MAX_BYTES = 1024 * 1024
MAX_MESSAGES = 500

# Derived from the golden corpus so samples cannot drift from the replay fixtures.
SAMPLE_FILES = tuple(dict.fromkeys(case.fixture for case in CASES))

# Module-level FieldInfo so parameter defaults are names, not function calls
# (ruff B008). FastAPI introspects the FieldInfo object at route-registration time.
_FILE_FIELD = File(...)


def _factory(request: Request):
    return session_factory(request)


def _error(request: Request, message: str, status_code: int = 422):
    return render(request, "console/upload_result.html", error=message, status_code=status_code)


def _count_existing(session, pairs: set[tuple[str, str]], channel: str) -> int:
    """How many of the uploaded natural keys already landed before this send.

    ACK AA counts acceptances, not creations: the listener answers AA for
    re-deliveries too. Created-vs-existing must come from the database.
    """
    if not pairs:
        return 0
    control_ids = {control for _source, control in pairs}
    rows = session.execute(
        select(IngestMessage.source_system, IngestMessage.external_control_id).where(
            IngestMessage.channel == channel,
            IngestMessage.external_control_id.in_(control_ids),
        )
    ).all()
    return sum(1 for row in rows if (row.source_system, row.external_control_id) in pairs)


def _summarise(session, pairs: set[tuple[str, str]], channel: str) -> dict[str, int]:
    """Counts scoped to the uploaded messages (not the whole database)."""
    control_ids = {control for _source, control in pairs}
    rows = (
        session.execute(
            select(IngestMessage).where(
                IngestMessage.channel == channel,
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


def _rule_codes(session, pairs: set[tuple[str, str]], channel: str) -> list[str]:
    """Distinct DQA rule codes fired for the uploaded messages, in code order.

    Post-filtered on (source, control) for the same reason as _summarise: a
    control id can repeat across source systems.
    """
    if not pairs:
        return []
    control_ids = {control for _source, control in pairs}
    rows = session.execute(
        select(
            IngestMessage.source_system,
            IngestMessage.external_control_id,
            DqaFinding.rule_code,
        )
        .join(DqaFinding, DqaFinding.raw_message_id == IngestMessage.id)
        .where(
            IngestMessage.channel == channel,
            IngestMessage.external_control_id.in_(control_ids),
        )
    ).all()
    return sorted({code for source, control, code in rows if (source, control) in pairs})


def _identity(protocol: str, message: str) -> tuple[str, str]:
    """Natural key (source system, control id) from the protocol's own header."""
    if protocol == "astm":
        header = parse_header(message)
        return (header.sender, header.control_id)
    msh = parse_msh_fields(message.encode("ascii", errors="replace"))
    return (msh.sending_app, msh.control_id)


@router.get("/upload")
def upload_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    require_role(request, "operator")
    return render(
        request,
        "console/upload.html",
        max_bytes=MAX_BYTES,
        max_messages=MAX_MESSAGES,
        samples=SAMPLE_FILES,
    )


@router.get("/upload/sample/{name}")
def upload_sample(request: Request, name: str):
    """Serve a committed fixture so an operator can exercise the path immediately.

    The name is matched against a fixed whitelist, so no request path ever
    reaches the filesystem.
    """
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    require_role(request, "operator")
    if name not in SAMPLE_FILES:
        raise HTTPException(status_code=404, detail="unknown sample")
    return Response(
        content=load_fixture(name),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )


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
        protocol = detect_protocol(text)
        if protocol == "astm":
            messages = split_astm_messages(text, max_messages=MAX_MESSAGES)
        else:
            messages = split_messages(text, max_messages=MAX_MESSAGES)
    except ValueError as exc:
        return _error(request, str(exc))
    channel = "lis2a2" if protocol == "astm" else "hl7_mllp"

    pairs: set[tuple[str, str]] = set()
    rejected = 0
    for message in messages:
        try:
            pairs.add(_identity(protocol, message))
        except (MllpFramingError, AstmFramingError):
            rejected += 1

    settings = Settings()

    with session_scope(_factory(request)) as session:
        pre_existing = _count_existing(session, pairs, channel)
    # This route runs on the server's event loop: await the coroutine directly.
    counts: dict[str, int]
    try:
        if protocol == "astm":
            counts = await send_astm_batch_async(messages, settings.astm_host, settings.astm_port)
            ok_label, bad_label = "ack", "nak"
            ok_count, bad_count = counts["ack"], counts["nak"]
        else:
            counts = await send_batch_async(messages, settings.mllp_host, settings.mllp_port)
            ok_label, bad_label = "aa", "ae"
            ok_count, bad_count = counts["aa"], counts["ae"]
    except TimeoutError:
        return _error(
            request,
            f"the {protocol} listener accepted the connection but did not reply in time. "
            "Nothing further was sent. Check System health and the listener logs.",
        )
    except OSError as exc:
        # TimeoutError subclasses OSError, so its clause must stay above this one.
        return _error(
            request,
            f"the {protocol} listener is not accepting connections ({exc}). Nothing was "
            "sent. Start the stack with make up, then check System health.",
        )

    with session_scope(_factory(request)) as session:
        gate = gate_pending(session)
        summary = _summarise(session, pairs, channel)
        rule_codes = _rule_codes(session, pairs, channel)
        record_audit(
            session,
            user.id,
            "file_upload",
            f"name={file.filename} protocol={protocol} "
            f"messages={len(messages)} landed={summary['landed']}",
        )

    return render(
        request,
        "console/upload_result.html",
        error=None,
        filename=file.filename or f"upload.{protocol}",
        protocol=protocol,
        messages=len(messages),
        rejected=rejected,
        ack_ok_label=ok_label,
        ack_bad_label=bad_label,
        ack_ok=ok_count,
        ack_bad=bad_count,
        summary=summary,
        gate=gate,
        new_landed=max(0, summary["landed"] - pre_existing),
        rule_codes=rule_codes,
    )
