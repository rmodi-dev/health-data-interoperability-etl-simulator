"""Integration tests: promotion builds the core chain, refuses bad rows, is idempotent."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.core.promote import promote_passed, promote_staged_result
from hios.db.models import LabOrder, LabResult, Patient, Specimen, StagedLabResult
from hios.db.repository import land_message, stage_result
from hios.dq.gate import gate_pending
from hios.ingest.hl7 import parse_oru_r01
from hios.simulator.generator import generate_batch

pytestmark = pytest.mark.integration


def _stage(db_session: Session, payload: str, control_id: str) -> None:
    landing = land_message(
        db_session,
        channel="hl7_mllp",
        source_system="SYNTH_LIS",
        external_control_id=control_id,
        payload=payload,
    )
    for record in parse_oru_r01(payload):
        stage_result(db_session, landing.message.id, record)


def _clean_payload() -> str:
    return generate_batch(1, seed=42, malformed_ratio=0.0)[0].payload


def test_promote_passed_builds_core_chain(db_session: Session) -> None:
    _stage(db_session, _clean_payload(), "PROMO-1")
    gate_pending(db_session)
    summary = promote_passed(db_session)
    assert summary == {"eligible": 1, "created": 1, "existing": 0}

    result = db_session.execute(select(LabResult)).scalar_one()
    assert result.value_numeric == Decimal("13.5")
    assert result.reference_low == Decimal("12.0")
    assert result.reference_high == Decimal("16.0")
    assert result.unit_system == "http://unitsofmeasure.org"

    patient = db_session.execute(select(Patient)).scalar_one()
    assert patient.id == result.patient_id
    assert patient.identifier_value.startswith("MRN-")
    order = db_session.execute(select(LabOrder)).scalar_one()
    assert order.id == result.lab_order_id
    specimen = db_session.execute(select(Specimen)).scalar_one()
    assert specimen.id == result.specimen_id
    assert specimen.specimen_identifier.startswith("SPM-")


def test_promote_refuses_quarantined(db_session: Session) -> None:
    normal = _clean_payload()
    lines = [s for s in normal.split("\r") if s and not s.startswith("PID|")]
    _stage(db_session, "\r".join(lines) + "\r", "PROMO-BAD")
    gate_pending(db_session)
    summary = promote_passed(db_session)
    assert summary["eligible"] == 0
    assert summary["created"] == 0
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    with pytest.raises(ValueError):
        promote_staged_result(db_session, staged.id)
    assert db_session.execute(select(func.count()).select_from(LabResult)).scalar_one() == 0


def test_promote_is_idempotent(db_session: Session) -> None:
    _stage(db_session, _clean_payload(), "PROMO-2")
    gate_pending(db_session)
    first = promote_passed(db_session)
    second = promote_passed(db_session)
    assert first["created"] == 1
    assert second == {"eligible": 1, "created": 0, "existing": 1}
    assert db_session.execute(select(func.count()).select_from(LabResult)).scalar_one() == 1
    assert db_session.execute(select(func.count()).select_from(Patient)).scalar_one() == 1
    assert db_session.execute(select(func.count()).select_from(LabOrder)).scalar_one() == 1


def test_promote_requires_filler_order_and_observed_time(db_session: Session) -> None:
    _stage(db_session, _clean_payload(), "PROMO-3")
    staged = db_session.execute(select(StagedLabResult)).scalar_one()
    staged.dqa_disposition = "passed"
    staged.filler_order_id = None
    db_session.flush()
    with pytest.raises(ValueError):
        promote_staged_result(db_session, staged.id)
    staged.filler_order_id = "F-1"
    staged.observed_at = None
    db_session.flush()
    with pytest.raises(ValueError):
        promote_staged_result(db_session, staged.id)
