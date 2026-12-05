"""Curate/promote: passed staged observations into the core layer.

Identity resolves by upsert on natural keys (patient, order, specimen); the
curated result is idempotent on staged_result_id via ON CONFLICT + RETURNING.
Quarantined rows are never promoted: the gate's verdict is the only door into
core. Caller owns the transaction boundary; these functions never commit.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from hios.db.models import (
    UCUM_SYSTEM,
    IngestMessage,
    LabOrder,
    LabResult,
    Patient,
    Specimen,
    StagedLabResult,
)
from hios.values import parse_reference_range

DEFAULT_IDENTIFIER_SYSTEM = "urn:hios:synthetic:mrn"


@dataclass(frozen=True, slots=True)
class PromotionResult:
    result: LabResult
    created: bool


def _upsert_patient(session: Session, staged: StagedLabResult) -> uuid.UUID:
    system = staged.patient_assigning_authority or DEFAULT_IDENTIFIER_SYSTEM
    stmt = (
        pg_insert(Patient)
        .values(
            id=uuid.uuid4(),
            identifier_system=system,
            identifier_value=staged.patient_identifier,
            family_name=staged.patient_family_name,
            given_name=staged.patient_given_name,
            birth_date=staged.patient_birth_date,
            sex=staged.patient_sex,
        )
        .on_conflict_do_nothing(index_elements=["identifier_system", "identifier_value"])
        .returning(Patient.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        return new_id
    return session.execute(
        select(Patient.id).where(
            Patient.identifier_system == system,
            Patient.identifier_value == staged.patient_identifier,
        )
    ).scalar_one()


def _upsert_order(
    session: Session, staged: StagedLabResult, patient_id: uuid.UUID, source_system: str
) -> uuid.UUID:
    if staged.filler_order_id is None:
        raise ValueError("cannot promote: filler_order_id is required for a curated order")
    stmt = (
        pg_insert(LabOrder)
        .values(
            id=uuid.uuid4(),
            patient_id=patient_id,
            placer_order_id=staged.placer_order_id,
            filler_order_id=staged.filler_order_id,
            source_system=source_system,
        )
        .on_conflict_do_nothing(index_elements=["filler_order_id", "source_system"])
        .returning(LabOrder.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        return new_id
    return session.execute(
        select(LabOrder.id).where(
            LabOrder.filler_order_id == staged.filler_order_id,
            LabOrder.source_system == source_system,
        )
    ).scalar_one()


def _upsert_specimen(
    session: Session, staged: StagedLabResult, order_id: uuid.UUID
) -> uuid.UUID | None:
    if staged.specimen_identifier is None:
        return None
    stmt = (
        pg_insert(Specimen)
        .values(
            id=uuid.uuid4(),
            lab_order_id=order_id,
            specimen_identifier=staged.specimen_identifier,
            type_code=None,
            collected_at=staged.observed_at,
        )
        .on_conflict_do_nothing(index_elements=["lab_order_id", "specimen_identifier"])
        .returning(Specimen.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        return new_id
    return session.execute(
        select(Specimen.id).where(
            Specimen.lab_order_id == order_id,
            Specimen.specimen_identifier == staged.specimen_identifier,
        )
    ).scalar_one()


def promote_staged_result(session: Session, staged_id: uuid.UUID) -> PromotionResult:
    """Promote one quality-passed observation. Idempotent on staged_result_id."""
    staged = session.get(StagedLabResult, staged_id)
    if staged is None:
        raise LookupError(f"staged result {staged_id} not found")
    if staged.dqa_disposition != "passed":
        raise ValueError(
            f"disposition is {staged.dqa_disposition!r}; only 'passed' rows may be promoted"
        )
    if staged.filler_order_id is None:
        raise ValueError("cannot promote: filler_order_id is required for a curated order")
    if staged.observed_at is None:
        raise ValueError("cannot promote: observed_at is required for a curated result")
    if staged.value_numeric is None and staged.value_text is None:
        raise ValueError("cannot promote: result has neither a numeric nor a text value")

    raw = session.get(IngestMessage, staged.raw_message_id)
    if raw is None:
        raise LookupError(f"raw message {staged.raw_message_id} not found")

    patient_id = _upsert_patient(session, staged)
    order_id = _upsert_order(session, staged, patient_id, raw.source_system)
    specimen_id = _upsert_specimen(session, staged, order_id)
    low, high = parse_reference_range(staged.reference_range_text)

    stmt = (
        pg_insert(LabResult)
        .values(
            id=uuid.uuid4(),
            staged_result_id=staged.id,
            patient_id=patient_id,
            lab_order_id=order_id,
            specimen_id=specimen_id,
            test_code=staged.test_code,
            test_code_system=staged.test_code_system,
            test_display=staged.test_display,
            value_numeric=staged.value_numeric,
            value_text=staged.value_text,
            unit_code=staged.unit_code,
            unit_system=UCUM_SYSTEM if staged.unit_code else None,
            reference_low=low,
            reference_high=high,
            abnormal_flag=staged.abnormal_flag,
            result_status=staged.result_status,
            observed_at=staged.observed_at,
            issued_at=staged.issued_at,
        )
        .on_conflict_do_nothing(index_elements=["staged_result_id"])
        .returning(LabResult.id)
    )
    new_id: uuid.UUID | None = session.execute(stmt).scalar_one_or_none()
    if new_id is not None:
        created = session.get(LabResult, new_id)
        assert created is not None
        return PromotionResult(result=created, created=True)

    existing = session.execute(
        select(LabResult).where(LabResult.staged_result_id == staged.id)
    ).scalar_one()
    return PromotionResult(result=existing, created=False)


def promote_passed(session: Session) -> dict[str, int]:
    """Promote every passed staged row; return a summary. Never commits."""
    rows = (
        session.execute(select(StagedLabResult).where(StagedLabResult.dqa_disposition == "passed"))
        .scalars()
        .all()
    )
    created = 0
    for row in rows:
        if promote_staged_result(session, row.id).created:
            created += 1
    return {"eligible": len(rows), "created": created, "existing": len(rows) - created}
