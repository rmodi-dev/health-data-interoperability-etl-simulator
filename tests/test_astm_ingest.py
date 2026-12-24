"""Integration tests: ASTM over real TCP -> raw/stg -> gate -> FHIR."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from hios.core.promote import promote_passed
from hios.db.models import FhirResource, IngestMessage, StagedLabResult
from hios.db.session import build_session_factory
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.ingest.astm import ACK, ENQ, EOT, NAK, wrap_frame
from hios.ingest.astm_server import serve
from hios.simulator.generator import generate_astm_batch

pytestmark = pytest.mark.integration


def _message() -> str:
    return generate_astm_batch(1, seed=42, malformed_ratio=0.0)[0].payload


async def _exchange(factory: sessionmaker[Session], frames: list[bytes]) -> list[bytes]:
    server = await serve(factory, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    replies: list[bytes] = []
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        for frame in frames:
            writer.write(ENQ)
            await writer.drain()
            replies.append(await reader.readexactly(1))
            writer.write(frame)
            await writer.drain()
            replies.append(await reader.readexactly(1))
        writer.write(EOT)
        await writer.drain()
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()
    return replies


def test_valid_frame_lands_stages_and_acks(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    payload = _message()
    replies = asyncio.run(_exchange(factory, [wrap_frame(payload)]))
    assert replies == [ACK, ACK]
    raw = db_session.execute(select(IngestMessage)).scalar_one()
    assert raw.channel == "lis2a2"
    assert raw.ingest_status == "parsed"
    assert raw.source_system == "SYNTH_LIS"
    staged = db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
    assert staged >= 1


def test_replay_is_idempotent(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    frame = wrap_frame(_message())
    asyncio.run(_exchange(factory, [frame, frame]))
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 1


def test_bad_checksum_naks_and_lands_nothing(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    corrupt = bytearray(wrap_frame(_message()))
    corrupt[-3] = ord("0") if corrupt[-3] != ord("0") else ord("1")
    replies = asyncio.run(_exchange(factory, [bytes(corrupt)]))
    assert replies == [ACK, NAK]
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 0


def test_unparseable_records_land_parse_failed_and_ack(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    broken = _message().replace("||F||||", "||Q||||")
    replies = asyncio.run(_exchange(factory, [wrap_frame(broken)]))
    assert replies == [ACK, ACK]
    raw = db_session.execute(select(IngestMessage)).scalar_one()
    assert raw.ingest_status == "parse_failed"
    assert db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one() == 0


def test_astm_reaches_fhir_through_the_gate(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    asyncio.run(_exchange(factory, [wrap_frame(_message())]))
    gated = gate_pending(db_session)
    assert gated["quarantined"] == 0
    promoted = promote_passed(db_session)
    assert promoted["created"] >= 1
    published = publish_core(db_session)
    assert published["created"] >= 1
    types = db_session.execute(select(FhirResource.resource_type)).scalars().all()
    assert "Observation" in types
