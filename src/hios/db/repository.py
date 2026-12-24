"""Idempotent persistence for the ingest edge: land -> stage.

Transaction policy: these functions NEVER commit. The caller owns the boundary.

Idempotency is enforced by the database, not by read-then-write checks: each
insert uses ON CONFLICT DO NOTHING against a natural key and then reads back the
existing row. RETURNING (not rowcount) decides created-vs-existing, because the
psycopg driver reports -1 for conflicted inserts.

All data is SYNTHETIC.
"""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import asdict, dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from hios.db.models import IngestMessage, StagedLabResult
from hios.ingest.normalise import StagedResultInput


@dataclass(frozen=True, slots=True)
class LandingResult:
    message: IngestMessage
    created: bool


@dataclass(frozen=True, slots=True)
class StagingResult:
    staged: StagedLabResult
    created: bool


def payload_fingerprint(payload: str) -> tuple[str, int]:
    """Return (sha256 hex, byte length). Rejects NUL, which PostgreSQL TEXT cannot store."""
    if "\x00" in payload:
        raise ValueError(
            "payload contains NUL (0x00). Strip MLLP/LIS2-A2 framing characters before landing."
        )
    raw = payload.encode("utf-8")
    return hashlib.sha256(raw).hexdigest(), len(raw)


def land_message(
    session: Session,
    *,
    channel: str,
    source_system: str,
    external_control_id: str,
    payload: str,
    transport_meta: dict[str, Any] | None = None,
) -> LandingResult:
    """raw: land one message. Re-delivery of the same natural key is a no-op."""
    digest, byte_length = payload_fingerprint(payload)
    stmt = (
        pg_insert(IngestMessage)
        .values(
            id=uuid.uuid4(),
            channel=channel,
            source_system=source_system,
            external_control_id=external_control_id,
            payload=payload,
            payload_sha256=digest,
            byte_length=byte_length,
            transport_meta=transport_meta or {},
            ingest_status="landed",
        )
        .on_conflict_do_nothing(index_elements=["channel", "source_system", "external_control_id"])
        .returning(IngestMessage.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        created = session.get(IngestMessage, new_id)
        assert created is not None
        return LandingResult(message=created, created=True)

    existing = session.execute(
        select(IngestMessage).where(
            IngestMessage.channel == channel,
            IngestMessage.source_system == source_system,
            IngestMessage.external_control_id == external_control_id,
        )
    ).scalar_one()
    return LandingResult(message=existing, created=False)


def stage_result(
    session: Session, raw_message_id: uuid.UUID, data: StagedResultInput
) -> StagingResult:
    """stg: one normalised observation, unique per (raw message, source locator)."""
    stmt = (
        pg_insert(StagedLabResult)
        .values(id=uuid.uuid4(), raw_message_id=raw_message_id, **asdict(data))
        .on_conflict_do_nothing(index_elements=["raw_message_id", "source_locator"])
        .returning(StagedLabResult.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        created = session.get(StagedLabResult, new_id)
        assert created is not None
        return StagingResult(staged=created, created=True)

    existing = session.execute(
        select(StagedLabResult).where(
            StagedLabResult.raw_message_id == raw_message_id,
            StagedLabResult.source_locator == data.source_locator,
        )
    ).scalar_one()
    return StagingResult(staged=existing, created=False)


def set_ingest_status(session: Session, message_id: uuid.UUID, status: str) -> None:
    """Record the ingest verdict (parsed / parse_failed). Caller owns the commit."""
    message = session.get(IngestMessage, message_id)
    if message is None:
        raise LookupError(f"ingest message {message_id} not found")
    message.ingest_status = status
    session.flush()
