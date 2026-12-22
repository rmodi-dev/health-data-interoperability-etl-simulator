"""Integration tests: publishing core rows to fhir.resource, idempotently."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from hios.core.promote import promote_passed
from hios.db.models import FhirResource
from hios.db.repository import land_message, stage_result
from hios.dq.gate import gate_pending
from hios.fhir.r4b import OBSERVATION_STATUS, REPORT_STATUS, publish_core
from hios.ingest.hl7 import parse_oru_r01

pytestmark = pytest.mark.integration


def _oru(control_id: str) -> str:
    return (
        f"MSH|^~&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control_id}|P|2.5.1\r"
        f"PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M\r"
        f"OBR|1|ORD-{control_id}|FIL-{control_id}|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-{control_id}^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )


def _oru_amendment(control_id: str, status: str) -> str:
    """Same patient/order/specimen identity as a restatement; only control id + status vary."""
    return (
        f"MSH|^~&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control_id}|P|2.5.1\r"
        f"PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M\r"
        f"OBR|1|ORD-AMEND|FIL-AMEND|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-AMEND^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||{status}||||20260101010000\r"
    )


def _land_gate_promote(db_session: Session, control_id: str, payload: str | None = None) -> None:
    payload = payload if payload is not None else _oru(control_id)
    landing = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id=control_id,
        payload=payload,
    )
    for record in parse_oru_r01(payload):
        stage_result(db_session, landing.message.id, record)
    gate_pending(db_session)
    promote_passed(db_session)


def test_publish_creates_four_resources_and_is_idempotent(db_session: Session) -> None:
    _land_gate_promote(db_session, "FHIR-1")
    assert publish_core(db_session) == {"results": 1, "created": 4, "existing": 0}
    assert publish_core(db_session) == {"results": 1, "created": 0, "existing": 4}
    types = db_session.execute(select(FhirResource.resource_type)).scalars().all()
    assert sorted(types) == ["DiagnosticReport", "Observation", "Patient", "Specimen"]


def test_published_statuses_are_fhir_words_only(db_session: Session) -> None:
    _land_gate_promote(db_session, "FHIR-2")
    publish_core(db_session)
    rows = db_session.execute(select(FhirResource)).scalars().all()
    allowed = set(OBSERVATION_STATUS.values()) | set(REPORT_STATUS.values())
    for row in rows:
        if "status" in row.payload:
            assert row.payload["status"] in allowed
        assert row.profile_declared is not None
    observation = next(r for r in rows if r.resource_type == "Observation")
    assert observation.payload["code"]["coding"][0]["system"] == "http://loinc.org"


def test_corrected_restatement_is_a_new_immutable_snapshot(db_session: Session) -> None:
    _land_gate_promote(db_session, "AMEND-1", _oru_amendment("AMEND-1", "F"))
    assert publish_core(db_session) == {"results": 1, "created": 4, "existing": 0}

    original = db_session.execute(
        select(FhirResource).where(FhirResource.resource_type == "Observation")
    ).scalar_one()

    original_sha = original.payload_sha256
    original_logical_id = original.logical_id

    _land_gate_promote(db_session, "AMEND-2", _oru_amendment("AMEND-2", "C"))
    assert publish_core(db_session) == {"results": 2, "created": 2, "existing": 6}

    observations = (
        db_session.execute(select(FhirResource).where(FhirResource.resource_type == "Observation"))
        .scalars()
        .all()
    )

    assert len(observations) == 2
    assert {o.payload["status"] for o in observations} == {"final", "corrected"}
    assert all(o.version_id == "1" for o in observations)
    assert len({o.logical_id for o in observations}) == 2

    unchanged = next(o for o in observations if o.logical_id == original_logical_id)
    assert unchanged.payload_sha256 == original_sha
    assert unchanged.payload["status"] == "final"

    patients = (
        db_session.execute(select(FhirResource).where(FhirResource.resource_type == "Patient"))
        .scalars()
        .all()
    )
    assert len(patients) == 1
