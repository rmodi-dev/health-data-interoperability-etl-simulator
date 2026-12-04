"""Integration tests: generated feed -> listener -> idempotent raw/stg rows."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from hios.db.models import IngestMessage, StagedLabResult
from hios.db.session import build_session_factory
from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame
from hios.ingest.server import serve
from hios.simulator.generator import generate_batch

pytestmark = pytest.mark.integration


async def _send(payloads: list[str], factory: sessionmaker[Session]) -> list[bytes]:
    server = await serve(factory, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    acks: list[bytes] = []
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        for payload in payloads:
            writer.write(wrap_frame(payload.encode("ascii")))
            await writer.drain()
            acks.append(unwrap_frame(await reader.readuntil(EB + CR)))
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()
    return acks


def test_feed_batch_lands_stages_and_replay_is_idempotent(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    batch = generate_batch(5, seed=42, malformed_ratio=0.0)
    payloads = [m.payload for m in batch]
    acks = asyncio.run(_send(payloads, factory))
    assert all(b"MSA|AA|" in a for a in acks)
    expected_staged = sum(m.obx_count for m in batch)
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 5
    assert (
        db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
        == expected_staged
    )
    asyncio.run(_send(payloads, factory))
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 5
    assert (
        db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
        == expected_staged
    )


def test_feed_missing_pid_stages_empty_identifier(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    normal = generate_batch(1, seed=42, malformed_ratio=0.0)[0]
    lines = [s for s in normal.payload.split("\r") if s and not s.startswith("PID|")]
    payload = "\r".join(lines) + "\r"
    (ack,) = asyncio.run(_send([payload], factory))
    assert b"MSA|AA|" in ack
    raw_id = db_session.execute(
        select(IngestMessage.id).where(IngestMessage.external_control_id == normal.control_id)
    ).scalar_one()
    identifiers = (
        db_session.execute(
            select(StagedLabResult.patient_identifier).where(
                StagedLabResult.raw_message_id == raw_id
            )
        )
        .scalars()
        .all()
    )
    assert identifiers and all(i == "" for i in identifiers)
