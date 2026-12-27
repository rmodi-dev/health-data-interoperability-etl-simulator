"""Acceptance tests: HL7 file upload lands/stages/gates via the MLLP path.

Most tests fake the transport for speed and determinism; one regression test
drives the REAL listener over TCP from the async route, because a fake cannot
catch event-loop misuse (asyncio.run inside a running loop).
"""

import asyncio
import json
import re
import threading
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hios.auth.models import AuditLog
from hios.auth.service import create_session, register_user
from hios.db.models import DqaFinding, IngestMessage, StagedLabResult
from hios.db.repository import land_message, set_ingest_status, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.ingest.astm import parse_header, parse_lis2a2
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.server import serve
from hios.simulator.generator import generate_astm_batch
from hios.web import routes_upload
from hios.web.app import create_app

pytestmark = pytest.mark.integration


def _oru(control: str, value: str = "13.5", obx: int = 1, pid: bool = True) -> str:
    lines = [
        f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control}|P|2.5.1",
    ]
    if pid:
        lines.append("PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M")
    lines += [
        f"OBR|1|ORD-{control}|FIL-{control}|718-7^Hemoglobin^LN|||20260101000000",
        f"SPM|1|SPM-{control}^^^SYNTH",
    ]
    for i in range(1, obx + 1):
        lines.append(
            f"OBX|{i}|NM|718-7^Hemoglobin^LN||{value}|g/dL|12.0-16.0|N|||F||||20260101010000"
        )
    return "\r".join(lines) + "\r"


@pytest.fixture
def up_client(pg_engine, monkeypatch) -> Iterator[TestClient]:
    async def fake_send(payloads, host, port):
        factory = build_session_factory(pg_engine)
        aa = ae = 0
        for payload in payloads:
            control = payload.split("\r")[0].split("|")[9]
            try:
                records = parse_oru_r01(payload)
            except ValueError:
                records = None
            with session_scope(factory) as session:
                landing = land_message(
                    session,
                    channel="hl7_mllp",
                    source_system="SYNTH_LIS",
                    external_control_id=control,
                    payload=payload,
                )
                if records is None:
                    set_ingest_status(session, landing.message.id, "parse_failed")
                    ae += 1
                else:
                    for record in records:
                        stage_result(session, landing.message.id, record)
                    set_ingest_status(session, landing.message.id, "parsed")
                    aa += 1
        return {"aa": aa, "ae": ae}

    async def fake_send_astm(payloads, host, port):
        factory = build_session_factory(pg_engine)
        ack = nak = 0
        for payload in payloads:
            try:
                header = parse_header(payload)
                records = parse_lis2a2(payload)
            except ValueError:
                nak += 1
                continue
            with session_scope(factory) as session:
                landing = land_message(
                    session,
                    channel="lis2a2",
                    source_system=header.sender,
                    external_control_id=header.control_id,
                    payload=payload,
                )
                for record in records:
                    stage_result(session, landing.message.id, record)
                set_ingest_status(session, landing.message.id, "parsed")
                ack += 1
        return {"ack": ack, "nak": nak}

    monkeypatch.setattr(routes_upload, "send_batch_async", fake_send)
    monkeypatch.setattr(routes_upload, "send_astm_batch_async", fake_send_astm)
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="up@example.org", password="pw-up", role="operator")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        client.get("/console/upload")
        yield client


def _post(client: TestClient, content: str, name: str = "feed.hl7"):
    return client.post(
        "/console/upload",
        files={"file": (name, content.encode(), "text/plain")},
        data={"csrf_token": client.cookies["hios_csrf"]},
    )


def test_upload_lands_stages_gates(up_client: TestClient) -> None:
    r = _post(up_client, _oru("UP-A", obx=2) + _oru("UP-B"))
    assert r.status_code == 200
    assert "2 message(s) sent" in r.text
    assert "aa=2" in r.text
    assert "New messages landed: 2" in r.text
    assert "gated=3" in r.text


def test_reupload_is_idempotent(up_client: TestClient) -> None:
    content = _oru("UP-IDEM")
    assert _post(up_client, content).status_code == 200
    r = _post(up_client, content)
    assert r.status_code == 200
    assert "New messages landed: 0" in r.text
    assert "Already landed: 1" in r.text


def test_missing_pid_quarantined_with_findings(up_client: TestClient, pg_engine) -> None:
    # DQ-01 (patient identifier present) is an error: the row is quarantined, not dropped.
    r = _post(up_client, _oru("UP-BAD", pid=False))
    assert r.status_code == 200
    assert "quarantined=1" in r.text
    with session_scope(build_session_factory(pg_engine)) as session:
        findings = session.execute(select(DqaFinding)).scalars().all()
        assert any(f.rule_code == "DQ-01" for f in findings)


def test_non_numeric_nm_kept_as_text_and_passes(up_client: TestClient, pg_engine) -> None:
    # The parser keeps a non-numeric NM value as text; DQ-04 fires only when both
    # numeric and text are absent, so this row legitimately passes.
    r = _post(up_client, _oru("UP-TEXT", value="not-a-number"))
    assert r.status_code == 200
    assert "quarantined=0" in r.text
    with session_scope(build_session_factory(pg_engine)) as session:
        row = session.execute(select(StagedLabResult)).scalar_one()
        assert row.value_numeric is None
        assert row.value_text == "not-a-number"
        assert row.dqa_disposition == "passed"


def test_msh_only_message_lands_no_observations(up_client: TestClient, pg_engine) -> None:
    msh_only = "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|UP-MSH|P|2.5.1\r"
    r = _post(up_client, msh_only)
    assert r.status_code == 200
    assert "aa=1" in r.text
    assert "New messages landed: 1" in r.text
    assert "Parse failures: 0" in r.text
    with session_scope(build_session_factory(pg_engine)) as session:
        row = session.execute(
            select(IngestMessage).where(IngestMessage.external_control_id == "UP-MSH")
        ).scalar_one()
        assert row.ingest_status == "parsed"


def test_upload_requires_csrf(up_client: TestClient) -> None:
    r = up_client.post("/console/upload", files={"file": ("f.hl7", _oru("UP-CSRF").encode())})
    assert r.status_code == 403


def test_upload_forbidden_for_viewer(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="upview@example.org", password="pw-v", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        assert client.get("/console/upload").status_code == 403


def test_upload_post_forbidden_for_viewer(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="upview2@example.org", password="pw-v", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        client.get("/console")
        r = client.post(
            "/console/upload",
            files={"file": ("f.hl7", _oru("UP-V").encode())},
            data={"csrf_token": client.cookies["hios_csrf"]},
        )
        assert r.status_code == 403


def test_empty_file_rejected(up_client: TestClient) -> None:
    r = _post(up_client, "")
    assert r.status_code == 422
    assert "empty" in r.text


def test_oversize_file_rejected(up_client: TestClient) -> None:
    r = _post(up_client, "x" * (1024 * 1024 + 1))
    assert r.status_code == 422
    assert "KiB limit" in r.text


def test_upload_writes_audit(up_client: TestClient, pg_engine) -> None:
    _post(up_client, _oru("UP-AUDIT"), name="audit.hl7")
    with session_scope(build_session_factory(pg_engine)) as session:
        rows = (
            session.execute(select(AuditLog).where(AuditLog.action == "file_upload"))
            .scalars()
            .all()
        )
        assert any("name=audit.hl7" in (r.detail or "") for r in rows)


def test_upload_through_real_listener(pg_engine, monkeypatch) -> None:
    """Regression: the async route must await the transport, not asyncio.run it.

    Runs the REAL MLLP listener on a background thread with its own event loop
    and drives the upload over TCP with no fakes. A faked transport cannot
    catch 'asyncio.run() cannot be called from a running event loop'.
    """
    factory = build_session_factory(pg_engine)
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
        with session_scope(factory) as session:
            user = register_user(
                session, email="real@example.org", password="pw-r", role="operator"
            )
            _row, raw = create_session(session, user)
        with TestClient(create_app(session_factory=factory)) as client:
            client.cookies.set("hios_session", raw)
            client.get("/console/upload")
            r = _post(client, _oru("UP-REAL"), name="real.hl7")
        assert r.status_code == 200
        assert "aa=1" in r.text
        assert "New messages landed: 1" in r.text
        with session_scope(factory) as session:
            row = session.execute(
                select(IngestMessage).where(IngestMessage.external_control_id == "UP-REAL")
            ).scalar_one()
            assert row.ingest_status == "parsed"
    finally:
        loop_box["loop"].call_soon_threadsafe(stop_box["stop"].set)
        thread.join(timeout=5)


def _astm_file(seed: int = 21) -> str:
    return generate_astm_batch(1, seed=seed, malformed_ratio=0.0)[0].payload


def _post_astm(client: TestClient, content: str, name: str = "feed.astm"):
    """No protocol field: the route must detect ASTM from the H record."""
    return client.post(
        "/console/upload",
        files={"file": (name, content.encode(), "text/plain")},
        data={"csrf_token": client.cookies["hios_csrf"]},
    )


def test_astm_upload_lands_on_the_lis2a2_channel(up_client: TestClient, pg_engine) -> None:
    r = _post_astm(up_client, _astm_file())
    assert r.status_code == 200
    assert "1 message(s) sent" in r.text
    assert "ack=1" in r.text
    assert "New messages landed: 1" in r.text
    with session_scope(build_session_factory(pg_engine)) as session:
        row = session.execute(select(IngestMessage)).scalar_one()
        assert row.channel == "lis2a2"
        assert row.ingest_status == "parsed"


def test_astm_reupload_is_idempotent(up_client: TestClient) -> None:
    content = _astm_file(22)
    assert _post_astm(up_client, content).status_code == 200
    r = _post_astm(up_client, content)
    assert r.status_code == 200
    assert "New messages landed: 0" in r.text
    assert "Already landed: 1" in r.text


def test_protocol_is_detected_without_a_form_field(up_client: TestClient) -> None:
    hl7 = _post(up_client, _oru("UP-DETECT"))
    assert hl7.status_code == 200
    assert "(hl7)" in hl7.text
    astm = _post_astm(up_client, _astm_file(23))
    assert astm.status_code == 200
    assert "(astm)" in astm.text


def test_unrecognised_file_quotes_what_was_seen(up_client: TestClient) -> None:
    r = _post(up_client, "not an instrument file\r")
    assert r.status_code == 422
    assert "unrecognised instrument format" in r.text


def test_out_of_order_astm_file_names_the_record(up_client: TestClient) -> None:
    r = _post_astm(up_client, "L|1|N^^2160-0^Creatinine^LN|0.66|mg/dL|0\r")
    assert r.status_code == 422
    assert "ASTM L record" in r.text


def test_stopped_listener_reports_refusal_not_a_server_error(
    up_client: TestClient, monkeypatch
) -> None:
    """A stopped container raises OSError, not TimeoutError: it must still be a 422."""

    async def _refused(payloads, host, port):
        raise ConnectionRefusedError("[Errno 111] Connection refused")

    monkeypatch.setattr(routes_upload, "send_batch_async", _refused)
    monkeypatch.setattr(routes_upload, "send_astm_batch_async", _refused)
    hl7 = _post(up_client, _oru("UP-REFUSED"), name="refused.hl7")
    assert hl7.status_code == 422
    assert "not accepting connections" in hl7.text
    assert "make up" in hl7.text
    astm = _post_astm(up_client, _astm_file(31), name="refused.astm")
    assert astm.status_code == 422
    assert "not accepting connections" in astm.text


def test_unresponsive_listener_reports_a_timeout(up_client: TestClient, monkeypatch) -> None:
    """The route must surface a read timeout as an operator error, not a 500."""

    async def _timeout(payloads, host, port):
        raise TimeoutError

    monkeypatch.setattr(routes_upload, "send_batch_async", _timeout)
    r = _post(up_client, _oru("UP-TIMEOUT"), name="timeout.hl7")
    assert r.status_code == 422
    assert "did not reply in time" in r.text


def test_upload_surfaces_the_fired_rule_codes(up_client: TestClient) -> None:
    content = up_client.get("/console/upload/sample/hl7_unmapped.hl7").text
    r = _post(up_client, content, name="unmapped.hl7")
    assert r.status_code == 200
    assert "Rules fired:" in r.text
    assert "DQ-05" in r.text
    assert "1 accepted, 0 refused" in r.text


def test_sample_download_returns_the_committed_fixture(up_client: TestClient) -> None:
    r = up_client.get("/console/upload/sample/hl7_valid.hl7")
    assert r.status_code == 200
    assert 'attachment; filename="hl7_valid.hl7"' in r.headers["content-disposition"]
    assert r.text.startswith("MSH|")
    a = up_client.get("/console/upload/sample/astm_valid.astm")
    assert a.status_code == 200
    assert a.text.startswith("H|")


def test_unknown_sample_is_not_found(up_client: TestClient) -> None:
    assert up_client.get("/console/upload/sample/unknown.hl7").status_code == 404


def test_sample_download_forbidden_for_viewer(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="upsample@example.org", password="pw-v", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        assert client.get("/console/upload/sample/hl7_valid.hl7").status_code == 403


def test_upload_page_opts_into_swapping_error_fragments(up_client: TestClient) -> None:
    """htmx 2 does not swap 4xx by default, so an error fragment would be invisible."""
    page = up_client.get("/console/upload").text
    match = re.search(r"name=\"htmx-config\" content='([^']+)'", page)
    assert match, "upload page must carry an htmx-config meta tag"
    entries = json.loads(match.group(1))["responseHandling"]
    assert any(e["code"] == "[45].." and e["swap"] is True for e in entries)
