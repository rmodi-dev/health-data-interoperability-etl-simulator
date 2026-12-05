"""Integration test: materializing the leaf asset executes the whole chain."""

import pytest
from dagster import materialize
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.db.models import FhirResource, LabResult, StagedLabResult
from hios.db.repository import land_message, stage_result
from hios.db.session import build_session_factory, session_scope
from hios.ingest.hl7 import parse_oru_r01
from hios.pipeline.assets import DbResource, curated, fhir_resources, gated

pytestmark = pytest.mark.integration


def _oru(control_id: str) -> str:
    return (
        f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|{control_id}|P|2.5.1\r"
        f"PID|1||MRN-4242^^^SYNTH^MR||SYNTHETIC^Promo||19800101|M\r"
        f"OBR|1|ORD-{control_id}|FIL-{control_id}|718-7^Hemoglobin^LN|||20260101000000\r"
        f"SPM|1|SPM-{control_id}^^^SYNTH\r"
        f"OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
    )


def test_materialize_runs_gate_promote_publish(db_session: Session, pg_engine) -> None:
    payload = _oru("DAG-1")
    with session_scope(build_session_factory(pg_engine)) as session:
        landing = land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="DAG-1",
            payload=payload,
        )
        for record in parse_oru_r01(payload):
            stage_result(session, landing.message.id, record)

    # Pass the test database URL so Dagster operates on hios_test, not hios
    test_url = pg_engine.url.render_as_string(hide_password=False)
    result = materialize(
        [gated, curated, fhir_resources],
        resources={"db": DbResource(database_url=test_url)},
    )
    assert result.success

    # Query from a fresh session to see Dagster-committed changes
    with session_scope(build_session_factory(pg_engine)) as session:
        disposition = session.execute(select(StagedLabResult.dqa_disposition)).scalar_one()
        assert disposition == "passed"
        lab_result_count = session.execute(select(func.count()).select_from(LabResult)).scalar_one()
        assert lab_result_count == 1
        fhir_count = session.execute(select(func.count()).select_from(FhirResource)).scalar_one()
        assert fhir_count == 4
