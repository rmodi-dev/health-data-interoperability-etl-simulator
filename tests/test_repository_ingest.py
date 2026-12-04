"""Integration tests: idempotent land/stage and the MLLP listener end to end."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from hios.db.models import IngestMessage, StagedLabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory
from hios.ingest.hl7 import StagedResultInput, parse_oru_r01
from hios.ingest.mllp import CR, EB, unwrap_frame, wrap_frame
from hios.ingest.server import serve

pytestmark = pytest.mark.integration

MSG = (
    "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|T-1|P|2.5.1\r"
    "PID|1||MRN-123^^^SYNTH^MR||SYNTHETIC^Test^A||19800101|M\r"
    "OBR|1|ORD-1|FIL-1|718-7^Hemoglobin^LN|||20260101000000\r"
    "SPM|1|SPM-1^^^SYNTH\r"
    "OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F\r"
).encode("ascii")


def _input() -> StagedResultInput:
    return parse_oru_r01(MSG.decode("ascii"))[0]


def test_land_message_dedupes_natural_key(db_session: Session) -> None:
    first = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id="T-1",
        payload=MSG.decode("ascii"),
    )
    second = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id="T-1",
        payload=MSG.decode("ascii"),
    )
    assert first.created is True
    assert second.created is False
    assert second.message.id == first.message.id
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 1


def test_stage_result_idempotent_per_locator(db_session: Session) -> None:
    landing = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id="T-2",
        payload=MSG.decode("ascii"),
    )
    a = stage_result(db_session, landing.message.id, _input())
    b = stage_result(db_session, landing.message.id, _input())
    assert a.created is True
    assert b.created is False
    assert b.staged.id == a.staged.id
    assert b.staged.dqa_disposition == "pending"
    assert db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one() == 1


def test_land_rejects_nul_payload(db_session: Session) -> None:
    with pytest.raises(ValueError):
        land_message(
            db_session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="T-3",
            payload="MSH|x\x00y",
        )


async def _exchange(factory: sessionmaker[Session], frames: list[bytes]) -> list[bytes]:
    server = await serve(factory, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    acks: list[bytes] = []
    try:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        for frame in frames:
            writer.write(frame)
            await writer.drain()
            acks.append(unwrap_frame(await reader.readuntil(EB + CR)))
        writer.close()
        await writer.wait_closed()
    finally:
        server.close()
        await server.wait_closed()
    return acks


def test_mllp_valid_message_lands_stages_acks_aa(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    (ack,) = asyncio.run(_exchange(factory, [wrap_frame(MSG)]))
    assert b"MSA|AA|T-1" in ack
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 1
    assert db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one() == 1
    status = db_session.execute(select(IngestMessage.ingest_status)).scalar_one()
    assert status == "parsed"


def test_mllp_replay_is_idempotent(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    acks = asyncio.run(_exchange(factory, [wrap_frame(MSG), wrap_frame(MSG)]))
    assert all(b"MSA|AA|T-1" in a for a in acks)
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 1
    assert db_session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one() == 1


def test_mllp_bad_envelope_and_unparseable_msh_ack_ae(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    acks = asyncio.run(
        _exchange(factory, [b"NO-ENVELOPE" + EB + CR, wrap_frame(b"GARBAGE-NOT-MSH\r")])
    )
    assert all(b"MSA|AE|" in a for a in acks)
