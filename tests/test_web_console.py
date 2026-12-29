"""Acceptance tests: read-only console pages over a seeded medallion."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hios.auth.service import create_session, register_user
from hios.core.promote import promote_passed
from hios.db.models import LabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.ingest.astm import parse_lis2a2
from hios.ingest.hl7 import parse_oru_r01
from hios.simulator.generator import generate_astm_batch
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
def seeded(pg_engine) -> Iterator[tuple[TestClient, str]]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        payload = _oru("CON-1")
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="CON-1",
            payload=payload,
        )
        for record in parse_oru_r01(payload):
            stage_result(session, landing.message.id, record)
        gate_pending(session)
        promote_passed(session)
        publish_core(session)
        user = register_user(session, email="console@example.org", password="pw-c")
        _row, raw = create_session(session, user)
        result_id = str(session.execute(select(LabResult.id)).scalar_one())
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        yield client, result_id


def test_console_requires_auth(pg_engine) -> None:
    with TestClient(create_app(session_factory=build_session_factory(pg_engine))) as c:
        r = c.get("/console", follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/login"


def test_dashboard_and_summary(seeded) -> None:
    client, _ = seeded
    assert client.get("/console").status_code == 200
    frag = client.get("/console/summary")
    assert frag.status_code == 200
    assert "core" in frag.text


def test_findings_filter(seeded) -> None:
    client, _ = seeded
    assert client.get("/console/findings").status_code == 200
    assert client.get("/console/findings", params={"severity": "error"}).status_code == 200


def test_results_and_lineage(seeded) -> None:
    client, result_id = seeded
    assert client.get("/console/results").status_code == 200
    page = client.get(f"/console/results/{result_id}")
    assert page.status_code == 200
    assert "CON-1" in page.text


def test_fhir_browse_and_detail(seeded) -> None:
    client, _ = seeded
    browse = client.get("/console/fhir", params={"type": "Observation"})
    assert browse.status_code == 200
    import re

    m = re.search(r"/console/fhir/Observation/([0-9a-f-]+)", browse.text)
    assert m
    detail = client.get(f"/console/fhir/Observation/{m.group(1)}")
    assert detail.status_code == 200
    assert "Observation" in detail.text


def test_run_protocols_maps_only_audited_simulator_launches(seeded, pg_engine) -> None:
    from hios.auth.service import record_audit
    from hios.web.queries import run_protocols

    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        record_audit(
            session,
            None,
            "simulator_run",
            "count=2 seed=7 protocol=astm run_id=aaaa1111-2222-3333-4444-555566667777",
        )
        record_audit(session, None, "simulator_run", "count=2 seed=7 run_id=bbbb1111")
    with session_scope(factory) as session:
        found = run_protocols(session)
    assert found["aaaa1111-2222-3333-4444-555566667777"] == "astm"
    assert "bbbb1111" not in found


def test_findings_filters_are_faceted_selects(seeded, pg_engine) -> None:
    client, _ = seeded
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        payload = _oru("FACET-1").replace("MRN-4242^^^SYNTH^MR", "^^^SYNTH^MR")
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="FACET-1",
            payload=payload,
        )
        for record in parse_oru_r01(payload):
            stage_result(session, landing.message.id, record)
        gate_pending(session)
    page = client.get("/console/findings")
    assert page.status_code == 200
    assert '<select name="rule">' in page.text
    assert '<option value="DQ-01"' in page.text
    assert '<option value="completeness"' in page.text
    assert '<option value="error"' in page.text


def test_fhir_detail_states_version_snapshot_and_profile_boundary(seeded) -> None:
    import re

    client, _ = seeded
    browse = client.get("/console/fhir", params={"type": "Observation"})
    match = re.search(r"/console/fhir/Observation/([0-9a-f-]+)", browse.text)
    assert match
    detail = client.get(f"/console/fhir/Observation/{match.group(1)}")
    assert detail.status_code == 200
    assert "version 1" in detail.text
    assert "Snapshot" in detail.text
    assert "not an AU Core conformance claim" in detail.text


def test_results_list_shows_the_reference_range_without_padding(seeded) -> None:
    client, _ = seeded
    page = client.get("/console/results")
    assert page.status_code == 200
    assert "<th>Range</th>" in page.text
    assert "12–16" in page.text
    assert "12.000000–16.000000" not in page.text


def test_results_list_names_the_patient_and_the_flag_column(seeded) -> None:
    client, _ = seeded
    page = client.get("/console/results")
    assert page.status_code == 200
    assert "<th>Patient</th>" in page.text
    assert "<th>Flag</th>" in page.text
    assert "MRN-4242" in page.text


def test_results_list_names_both_channels_newest_first(seeded, pg_engine) -> None:
    client, _ = seeded
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        payload = generate_astm_batch(1, seed=52, malformed_ratio=0.0)[0].payload
        landing = land_message(
            session,
            channel="lis2a2",
            source_system="SYNTH_LIS",
            external_control_id="RES-ASTM",
            payload=payload,
        )
        for record in parse_lis2a2(payload):
            stage_result(session, landing.message.id, record)
        gate_pending(session)
        promote_passed(session)
    page = client.get("/console/results")
    assert page.status_code == 200
    assert "hl7_mllp" in page.text
    assert "lis2a2" in page.text
    assert page.text.index("lis2a2") < page.text.index("hl7_mllp")


def test_lineage_names_the_hl7_channel(seeded) -> None:
    client, result_id = seeded
    page = client.get(f"/console/results/{result_id}")
    assert page.status_code == 200
    assert "hl7_mllp" in page.text


def test_lineage_names_the_astm_channel(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        payload = generate_astm_batch(1, seed=41, malformed_ratio=0.0)[0].payload
        landing = land_message(
            session,
            channel="lis2a2",
            source_system="SYNTH_LIS",
            external_control_id="LIN-ASTM",
            payload=payload,
        )
        for record in parse_lis2a2(payload):
            stage_result(session, landing.message.id, record)
        gate_pending(session)
        promote_passed(session)
        publish_core(session)
        # One message carries 1-3 R records, so 1-3 core results. Take the first
        # deterministically; the disposable database holds only this message's rows.
        result_id = str(
            session.execute(select(LabResult.id).order_by(LabResult.id).limit(1)).scalar_one()
        )
        user = register_user(session, email="lineage@example.org", password="pw-l")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        page = client.get(f"/console/results/{result_id}")
    assert page.status_code == 200
    assert "lis2a2" in page.text


def test_lineage_404_for_unknown(seeded) -> None:
    client, _ = seeded
    assert client.get("/console/results/00000000-0000-0000-0000-000000000000").status_code == 404


def test_summary_reports_both_ingest_channels(seeded, pg_engine) -> None:
    client, _ = seeded
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        land_message(
            session,
            channel="lis2a2",
            source_system="SYNTH_LIS",
            external_control_id="CON-ASTM-1",
            payload=generate_astm_batch(1, seed=7, malformed_ratio=0.0)[0].payload,
        )
    frag = client.get("/console/summary")
    assert frag.status_code == 200
    assert "hl7_mllp" in frag.text
    assert "lis2a2" in frag.text
    assert "hl7_mllp" in client.get("/console").text
