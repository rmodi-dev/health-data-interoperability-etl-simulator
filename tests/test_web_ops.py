"""Acceptance tests: simulator page, run trigger + refresh fragments (MLLP send faked)."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from hios.auth.service import create_session, register_user
from hios.db.models import FhirResource, LabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.ingest.hl7 import parse_oru_r01
from hios.web import routes_ops
from hios.web.app import create_app

pytestmark = pytest.mark.integration


def _oru(control_id: str) -> str:
    return (
        f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control_id}|P|2.5.1\r"
        f"PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M\r"
        f"OBR|1|ORD-{control_id}|FIL-{control_id}|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-{control_id}^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )


@pytest.fixture
def op_client(pg_engine, monkeypatch) -> Iterator[TestClient]:
    def fake_send(payloads, host, port):
        return {"aa": len(payloads), "ae": 0}

    monkeypatch.setattr(routes_ops, "send_batch", fake_send)
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="op@example.org", password="pw-op", role="operator")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        client.get("/console")
        yield client


def test_simulator_page_for_operator(op_client: TestClient) -> None:
    r = op_client.get("/console/simulator")
    assert r.status_code == 200
    assert "Send batch" in r.text
    assert "Gate, promote, publish" in r.text


def test_dashboard_has_no_operator_forms(op_client: TestClient) -> None:
    r = op_client.get("/console")
    assert r.status_code == 200
    assert "Send batch" not in r.text
    assert "/console/simulator" in r.text


def test_simulator_page_forbidden_for_viewer(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="view@example.org", password="pw-v", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        assert client.get("/console/simulator").status_code == 403


def test_run_trigger_reports_counts(op_client: TestClient) -> None:
    r = op_client.post(
        "/console/runs",
        data={
            "count": 3,
            "seed": 7,
            "malformed_ratio": 0.0,
            "csrf_token": op_client.cookies["hios_csrf"],
        },
    )
    assert r.status_code == 200
    assert "Generated 3" in r.text


def test_run_trigger_requires_csrf(op_client: TestClient) -> None:
    assert op_client.post("/console/runs", data={"count": 3}).status_code == 403


def test_run_trigger_rejects_count_above_maximum(op_client: TestClient) -> None:
    r = op_client.post(
        "/console/runs",
        data={"count": 501, "csrf_token": op_client.cookies["hios_csrf"]},
    )
    assert r.status_code == 422
    assert "count:" in r.text


def test_run_trigger_rejects_ratio_out_of_range(op_client: TestClient) -> None:
    r = op_client.post(
        "/console/runs",
        data={"count": 3, "malformed_ratio": 1.5, "csrf_token": op_client.cookies["hios_csrf"]},
    )
    assert r.status_code == 422
    assert "malformed_ratio:" in r.text


def test_refresh_promotes_and_publishes(op_client: TestClient, pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        payload = _oru("OPS-1")
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="OPS-1",
            payload=payload,
        )
        for record in parse_oru_r01(payload):
            stage_result(session, landing.message.id, record)
    r = op_client.post("/console/refresh", data={"csrf_token": op_client.cookies["hios_csrf"]})
    assert r.status_code == 200
    assert "promoted=1" in r.text
    with session_scope(factory) as session:
        assert session.execute(select(func.count()).select_from(LabResult)).scalar_one() == 1
        assert session.execute(select(func.count()).select_from(FhirResource)).scalar_one() == 4


def test_refresh_forbidden_for_viewer(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="view@example.org", password="pw-v", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        client.get("/console")
        r = client.post("/console/refresh", data={"csrf_token": client.cookies["hios_csrf"]})
        assert r.status_code == 403


def test_simulator_nav_is_active(op_client: TestClient) -> None:
    r = op_client.get("/console/simulator")
    assert '<a href="/console/simulator" class="active" aria-current="page">' in r.text


def test_dashboard_nav_is_active(op_client: TestClient) -> None:
    r = op_client.get("/console")
    assert '<a href="/console" class="active" aria-current="page">' in r.text


def test_upload_nav_is_active(op_client: TestClient) -> None:
    r = op_client.get("/console/upload")
    assert '<a href="/console/upload" class="active" aria-current="page">' in r.text
