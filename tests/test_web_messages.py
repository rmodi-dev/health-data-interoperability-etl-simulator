"""Acceptance tests: landed-message browse and idempotent replay via the MLLP path."""

import asyncio
import threading
import uuid
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from hios.auth.models import AuditLog
from hios.auth.service import create_session, register_user
from hios.db.models import StagedLabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.server import serve
from hios.web import routes_messages
from hios.web.app import create_app

pytestmark = pytest.mark.integration


def _oru(control: str) -> str:
    return (
        f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control}|P|2.5.1\r"
        f"PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M\r"
        f"OBR|1|ORD-{control}|FIL-{control}|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-{control}^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )


def _seed(factory, control: str) -> str:
    with session_scope(factory) as session:
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id=control,
            payload=_oru(control),
        )
        for record in parse_oru_r01(_oru(control)):
            stage_result(session, landing.message.id, record)
        return str(landing.message.id)


def _client(factory, monkeypatch, *, role: str, email: str, fake_send) -> TestClient:
    if fake_send is not None:
        monkeypatch.setattr(routes_messages, "send_batch_async", fake_send)
    with session_scope(factory) as session:
        user = register_user(session, email=email, password="pw-x", role=role)
        _row, raw = create_session(session, user)
    client = TestClient(create_app(session_factory=factory))
    client.cookies.set("hios_session", raw)
    client.get("/console/messages")
    return client


@pytest.fixture
def msg_client(pg_engine, monkeypatch) -> Iterator[tuple[TestClient, str]]:
    factory = build_session_factory(pg_engine)
    message_id = _seed(factory, "MSG-1")

    async def fake_send(payloads, host, port):
        aa = ae = 0
        for payload in payloads:
            control = payload.split("\r")[0].split("|")[9]
            with session_scope(factory) as session:
                landing = land_message(
                    session,
                    channel="hl7_mllp",
                    source_system="SYNTH_LIS",
                    external_control_id=control,
                    payload=payload,
                )
                for record in parse_oru_r01(payload):
                    stage_result(session, landing.message.id, record)
                aa += 1
        return {"aa": aa, "ae": ae}

    client = _client(
        factory, monkeypatch, role="operator", email="msg@example.org", fake_send=fake_send
    )
    with client:
        yield client, message_id


def test_messages_page_lists_landed(msg_client) -> None:
    client, _mid = msg_client
    r = client.get("/console/messages")
    assert r.status_code == 200
    assert "MSG-1" in r.text
    assert "Replay" in r.text


def test_messages_page_viewer_has_no_replay_button(pg_engine, monkeypatch) -> None:
    factory = build_session_factory(pg_engine)
    _seed(factory, "MSG-V")
    client = _client(
        factory, monkeypatch, role="viewer", email="msgview@example.org", fake_send=None
    )
    with client:
        r = client.get("/console/messages")
        assert r.status_code == 200
        assert "MSG-V" in r.text
        # Assert on the control, not on prose: no button, no form, no Actions column.
        assert '<button type="submit">Replay</button>' not in r.text
        assert 'hx-post="/console/messages/' not in r.text
        assert "<th>Actions</th>" not in r.text


def test_replay_is_idempotent(msg_client, pg_engine) -> None:
    client, message_id = msg_client
    r = client.post(
        f"/console/messages/{message_id}/replay",
        data={"csrf_token": client.cookies["hios_csrf"]},
    )
    assert r.status_code == 200
    assert "already landed" in r.text
    assert "0 new" in r.text
    with session_scope(build_session_factory(pg_engine)) as session:
        count = session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
        assert count == 1


def test_replay_requires_csrf(msg_client) -> None:
    client, message_id = msg_client
    r = client.post(f"/console/messages/{message_id}/replay")
    assert r.status_code == 403


def test_replay_forbidden_for_viewer(pg_engine, monkeypatch) -> None:
    factory = build_session_factory(pg_engine)
    message_id = _seed(factory, "MSG-V2")
    client = _client(
        factory, monkeypatch, role="viewer", email="msgview2@example.org", fake_send=None
    )
    with client:
        r = client.post(
            f"/console/messages/{message_id}/replay",
            data={"csrf_token": client.cookies["hios_csrf"]},
        )
        assert r.status_code == 403


def test_replay_unknown_message_404(msg_client) -> None:
    client, _mid = msg_client
    r = client.post(
        f"/console/messages/{uuid.uuid4()}/replay",
        data={"csrf_token": client.cookies["hios_csrf"]},
    )
    assert r.status_code == 404


def test_replay_writes_audit(msg_client, pg_engine) -> None:
    client, message_id = msg_client
    client.post(
        f"/console/messages/{message_id}/replay",
        data={"csrf_token": client.cookies["hios_csrf"]},
    )
    with session_scope(build_session_factory(pg_engine)) as session:
        rows = (
            session.execute(select(AuditLog).where(AuditLog.action == "message_replay"))
            .scalars()
            .all()
        )
        assert any("control_id=MSG-1" in (r.detail or "") for r in rows)


def test_replay_through_real_listener(pg_engine, monkeypatch) -> None:
    """Regression: replay awaits the real transport; idempotence holds over TCP."""
    factory = build_session_factory(pg_engine)
    message_id = _seed(factory, "MSG-REAL")
    ready = threading.Event()
    port_box: dict[str, int] = {}
    loop_box: dict[str, asyncio.AbstractEventLoop] = {}
    stop_box: dict[str, asyncio.Event] = {}

    def run_listener() -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        async def main() -> None:
            server = await serve(factory, host="127.0.0.1", port=0)
            port_box["port"] = server.sockets[0].getsockname()[1]
            loop_box["loop"] = loop
            stop_box["stop"] = asyncio.Event()
            ready.set()
            async with server:
                await stop_box["stop"].wait()

        loop.run_until_complete(main())
        loop.close()

    thread = threading.Thread(target=run_listener, daemon=True)
    thread.start()
    assert ready.wait(timeout=10), "listener did not start"
    monkeypatch.setenv("MLLP_HOST", "127.0.0.1")
    monkeypatch.setenv("MLLP_PORT", str(port_box["port"]))
    try:
        client = _client(
            factory, monkeypatch, role="operator", email="realmsg@example.org", fake_send=None
        )
        with client:
            r = client.post(
                f"/console/messages/{message_id}/replay",
                data={"csrf_token": client.cookies["hios_csrf"]},
            )
        assert r.status_code == 200
        assert "already landed" in r.text
        assert "0 new" in r.text
        with session_scope(factory) as session:
            count = session.execute(select(func.count()).select_from(StagedLabResult)).scalar_one()
            assert count == 1
    finally:
        loop_box["loop"].call_soon_threadsafe(stop_box["stop"].set)
        thread.join(timeout=5)
