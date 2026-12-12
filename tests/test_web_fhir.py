"""Acceptance tests: authenticated FHIR read/search over published resources."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hios.auth.models import AuditLog
from hios.auth.service import create_session, register_user
from hios.core.promote import promote_passed
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.dq.gate import gate_pending
from hios.fhir.r4b import publish_core
from hios.ingest.hl7 import parse_oru_r01
from hios.web.app import create_app

pytestmark = pytest.mark.integration


def _oru(control: str) -> str:
    return (
        f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control}|P|2.5.1\r"
        f"PID|1||MRN-7777^^^SYNTH^MR||SYNTHETIC^Fhir||19800101|M\r"
        f"OBR|1|ORD-{control}|FIL-{control}|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-{control}^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )


@pytest.fixture
def fhir_client(pg_engine) -> Iterator[tuple[TestClient, str]]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="FHIR-1",
            payload=_oru("FHIR-1"),
        )
        for record in parse_oru_r01(_oru("FHIR-1")):
            stage_result(session, landing.message.id, record)
        gate_pending(session)
        promote_passed(session)
        publish_core(session)
        user = register_user(session, email="fhir@example.org", password="pw-f", role="viewer")
        _row, raw = create_session(session, user)
    with session_scope(factory) as session:
        from hios.db.models import FhirResource

        patient = session.execute(
            select(FhirResource.logical_id).where(FhirResource.resource_type == "Patient")
        ).scalar_one()
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        yield client, patient


def test_metadata_is_fhir_json(fhir_client) -> None:
    client, _patient = fhir_client
    r = client.get("/fhir/metadata")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("application/fhir+json")
    assert r.json()["resourceType"] == "CapabilityStatement"


def test_patient_search_by_identifier(fhir_client) -> None:
    client, patient = fhir_client
    r = client.get("/fhir/Patient", params={"identifier": "MRN-7777"})
    assert r.status_code == 200
    body = r.json()
    assert body["resourceType"] == "Bundle"
    assert body["total"] == 1
    assert body["entry"][0]["resource"]["id"] == patient


def test_observation_search_by_patient(fhir_client) -> None:
    client, patient = fhir_client
    r = client.get("/fhir/Observation", params={"patient": patient})
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 1
    assert body["entry"][0]["resource"]["subject"]["reference"] == f"Patient/{patient}"


def test_read_returns_published_resource(fhir_client) -> None:
    client, patient = fhir_client
    r = client.get(f"/fhir/Patient/{patient}")
    assert r.status_code == 200
    assert r.json()["resourceType"] == "Patient"


def test_unknown_type_and_param_rejected(fhir_client) -> None:
    client, patient = fhir_client
    assert client.get("/fhir/Encounter").status_code == 404
    r = client.get("/fhir/Observation", params={"bogus": "1"})
    assert r.status_code == 400
    assert r.json()["resourceType"] == "OperationOutcome"
    # _count is a search parameter: it is validated on the search route.
    assert client.get("/fhir/Patient", params={"_count": "0"}).status_code == 400
    assert client.get("/fhir/Patient", params={"_count": "101"}).status_code == 400
    assert client.get("/fhir/Patient", params={"_count": "abc"}).status_code == 400
    # Read takes no search parameters; per FHIR they are ignored, not rejected.
    assert client.get(f"/fhir/Patient/{patient}", params={"_count": "0"}).status_code == 200


def test_missing_resource_is_operation_outcome(fhir_client) -> None:
    client, _patient = fhir_client
    r = client.get("/fhir/Patient/does-not-exist")
    assert r.status_code == 404
    assert r.json()["resourceType"] == "OperationOutcome"


def test_reads_and_searches_are_audited(fhir_client, pg_engine) -> None:
    client, patient = fhir_client
    client.get(f"/fhir/Patient/{patient}")
    client.get("/fhir/Observation", params={"patient": patient})
    with session_scope(build_session_factory(pg_engine)) as session:
        actions = session.execute(select(AuditLog.action)).scalars().all()
        assert "fhir_read" in actions
        assert "fhir_search" in actions
