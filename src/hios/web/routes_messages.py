"""Landed-message browse (viewer+) and idempotent replay (operator+)."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select

from hios.auth.service import record_audit
from hios.config import Settings
from hios.db.models import IngestMessage, StagedLabResult
from hios.db.session import session_scope
from hios.simulator.client import send_batch_async
from hios.web import queries
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/console/messages")


def _factory(request: Request):
    return session_factory(request)


def _staged_count(session, message_id: uuid.UUID) -> int:
    return session.execute(
        select(func.count())
        .select_from(StagedLabResult)
        .where(StagedLabResult.raw_message_id == message_id)
    ).scalar_one()


@router.get("")
def messages_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    with session_scope(_factory(request)) as session:
        rows = queries.messages_rows(session)
    return render(request, "console/messages.html", rows=rows)


@router.post("/{message_id}/replay")
async def replay(request: Request, message_id: uuid.UUID, csrf_token: str = Form("")):
    user = require_role(request, "operator")
    if not validate_csrf(request, csrf_token):
        return render(
            request, "console/replay_result.html", error="Invalid CSRF token.", status_code=403
        )
    with session_scope(_factory(request)) as session:
        message = session.get(IngestMessage, message_id)
        if message is None:
            return render(
                request, "console/replay_result.html", error="message not found", status_code=404
            )
        payload = message.payload
        control_id = message.external_control_id
        staged_before = _staged_count(session, message_id)

    settings = Settings()
    # Async route on the server loop: await the transport (never asyncio.run here).
    counts = await send_batch_async([payload], settings.mllp_host, settings.mllp_port)

    with session_scope(_factory(request)) as session:
        staged_after = _staged_count(session, message_id)
        record_audit(session, user.id, "message_replay", f"control_id={control_id}")
    return render(
        request,
        "console/replay_result.html",
        error=None,
        control_id=control_id,
        counts=counts,
        staged_after=staged_after,
        new_staged=staged_after - staged_before,
    )
