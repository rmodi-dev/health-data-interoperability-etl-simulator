"""Integration tests: the ASTM client drives the real listener over TCP."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from hios.db.models import IngestMessage
from hios.db.session import build_session_factory
from hios.ingest.astm_server import serve
from hios.simulator.astm_client import send_astm_batch_async
from hios.simulator.generator import generate_astm_batch

pytestmark = pytest.mark.integration

_NO_HEADER = "P|1||MRN-1\rL|1|N\r"


async def _send(payloads: list[str], factory: sessionmaker[Session]) -> dict[str, int]:
    server = await serve(factory, host="127.0.0.1", port=0)
    port = server.sockets[0].getsockname()[1]
    try:
        return await send_astm_batch_async(payloads, "127.0.0.1", port)
    finally:
        server.close()
        await server.wait_closed()


def _payloads(count: int, seed: int) -> list[str]:
    return [m.payload for m in generate_astm_batch(count, seed=seed, malformed_ratio=0.0)]


def test_batch_counts_one_ack_per_message(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    counts = asyncio.run(_send(_payloads(3, 11), factory))
    assert counts == {"ack": 3, "nak": 0}
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 3


def test_payload_without_an_h_record_is_naked(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    counts = asyncio.run(_send([_NO_HEADER], factory))
    assert counts == {"ack": 0, "nak": 1}
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 0


def test_batch_continues_after_a_refusal(db_session: Session, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    payloads = [_payloads(1, 12)[0], _NO_HEADER, _payloads(1, 13)[0]]
    counts = asyncio.run(_send(payloads, factory))
    assert counts == {"ack": 2, "nak": 1}
    assert db_session.execute(select(func.count()).select_from(IngestMessage)).scalar_one() == 2
