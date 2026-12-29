"""Read-only console queries: plain dicts for templates (no ORM in Jinja)."""

from __future__ import annotations

import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from hios.auth.models import AuditLog
from hios.db.models import (
    DqaFinding,
    FhirResource,
    IngestMessage,
    LabOrder,
    LabResult,
    Patient,
    Specimen,
    StagedLabResult,
)


def layer_counts(session: Session) -> dict[str, int]:
    def n(model: type) -> int:
        return session.execute(select(func.count()).select_from(model)).scalar_one()

    return {
        "raw": n(IngestMessage),
        "stg": n(StagedLabResult),
        "core": n(LabResult),
        "fhir": n(FhirResource),
        "findings": n(DqaFinding),
    }


def channel_counts(session: Session) -> list[dict[str, object]]:
    """Landed messages per ingest channel, so both wire protocols are visible."""
    rows = session.execute(
        select(IngestMessage.channel, func.count())
        .group_by(IngestMessage.channel)
        .order_by(IngestMessage.channel)
    ).all()
    return [{"channel": channel, "count": count} for channel, count in rows]


def severity_counts(session: Session) -> list[dict[str, object]]:
    rows = session.execute(
        select(DqaFinding.severity, func.count()).group_by(DqaFinding.severity)
    ).all()
    return [{"severity": s, "count": c} for s, c in rows]


def findings_rows(
    session: Session,
    *,
    rule: str | None = None,
    dimension: str | None = None,
    severity: str | None = None,
    limit: int = 200,
) -> list[dict[str, object]]:
    stmt = select(DqaFinding)
    if rule:
        stmt = stmt.where(DqaFinding.rule_code == rule)
    if dimension:
        stmt = stmt.where(DqaFinding.dama_dimension == dimension)
    if severity:
        stmt = stmt.where(DqaFinding.severity == severity)
    rows = session.execute(stmt.limit(limit)).scalars().all()
    return [
        {
            "rule_code": r.rule_code,
            "dama_dimension": r.dama_dimension,
            "severity": r.severity,
            "field_name": r.field_name,
            "detail": r.detail,
            "staged_result_id": str(r.staged_result_id),
        }
        for r in rows
    ]


def run_protocols(session: Session) -> dict[str, str]:
    """Map simulator run ids to the protocol they were launched with.

    Reads the console's own audit trail rather than Dagster run tags: the launch
    is audited with protocol= and run_id=, so attribution needs no schema guess.
    Runs with no such row (older launches, asset jobs) are simply absent.
    """
    rows = (
        session.execute(select(AuditLog.detail).where(AuditLog.action == "simulator_run"))
        .scalars()
        .all()
    )
    found: dict[str, str] = {}
    for detail in rows:
        parts: dict[str, str] = {}
        for token in (detail or "").split():
            key, sep, value = token.partition("=")
            if sep:
                parts[key] = value
        run_id = parts.get("run_id")
        protocol = parts.get("protocol")
        if run_id and protocol:
            found[run_id] = protocol
    return found


def findings_facets(session: Session) -> dict[str, list[str]]:
    """Distinct filter values present in dq.finding, for faceted selects.

    Facets reflect what has actually fired. The full nine-rule catalogue is
    documentation, linked from the page, so no rule literals are duplicated here.
    """
    return {
        "rules": sorted(session.execute(select(DqaFinding.rule_code).distinct()).scalars().all()),
        "dimensions": sorted(
            session.execute(select(DqaFinding.dama_dimension).distinct()).scalars().all()
        ),
        "severities": sorted(
            session.execute(select(DqaFinding.severity).distinct()).scalars().all()
        ),
    }


def _range_text(low: object, high: object) -> str:
    """Reference interval without trailing zeros; empty when either bound is absent.

    A range is an interval, not a measurement, so Numeric(18,6) padding is noise
    here. :f keeps the normalised Decimal out of exponent form.
    """
    if low is None or high is None:
        return ""
    return f"{low.normalize():f}–{high.normalize():f}"  # type: ignore[attr-defined]


def results_rows(session: Session, limit: int = 50) -> list[dict[str, object]]:
    """Newest-first, with the ingest channel.

    An unordered LIMIT is a non-deterministic slice: with more rows than the cap,
    a whole protocol can fall outside the window. Ordering by receipt makes the
    page reproducible and puts the latest feed first.
    """
    stmt = (
        select(
            LabResult,
            IngestMessage.channel,
            IngestMessage.received_at,
            Patient.identifier_value,
        )
        .join(StagedLabResult, LabResult.staged_result_id == StagedLabResult.id)
        .join(IngestMessage, StagedLabResult.raw_message_id == IngestMessage.id)
        .join(Patient, LabResult.patient_id == Patient.id)
        .order_by(IngestMessage.received_at.desc(), LabResult.id)
        .limit(limit)
    )
    return [
        {
            "id": str(r.id),
            "test_code": r.test_code,
            "test_display": r.test_display,
            "value": str(r.value_numeric if r.value_numeric is not None else r.value_text),
            "unit": r.unit_code,
            "status": r.result_status,
            "channel": channel,
            "received": received.isoformat() if received else "",
            "patient": patient,
            "flag": r.abnormal_flag or "",
            "reference": _range_text(r.reference_low, r.reference_high),
        }
        for r, channel, received, patient in session.execute(stmt).all()
    ]


def lineage(session: Session, result_id: uuid.UUID) -> dict[str, object] | None:
    result = session.get(LabResult, result_id)
    if result is None:
        return None
    staged = session.get(StagedLabResult, result.staged_result_id)
    raw = session.get(IngestMessage, staged.raw_message_id) if staged else None
    patient = session.get(Patient, result.patient_id)
    order = session.get(LabOrder, result.lab_order_id)
    specimen = session.get(Specimen, result.specimen_id) if result.specimen_id else None
    fhir = (
        session.execute(select(FhirResource).where(FhirResource.core_lab_result_id == result.id))
        .scalars()
        .all()
    )
    return {
        "result": {
            "id": str(result.id),
            "test_code": result.test_code,
            "value": str(result.value_numeric),
            "status": result.result_status,
        },
        "staged": {
            "id": str(staged.id),
            "locator": staged.source_locator,
            "disposition": staged.dqa_disposition,
        }
        if staged
        else None,
        "raw": {
            "id": str(raw.id),
            "channel": raw.channel,
            "control_id": raw.external_control_id,
            "sha256": raw.payload_sha256,
            "status": raw.ingest_status,
        }
        if raw
        else None,
        "patient": {"identifier": patient.identifier_value} if patient else None,
        "order": {"filler": order.filler_order_id} if order else None,
        "specimen": {"identifier": specimen.specimen_identifier} if specimen else None,
        "fhir": [{"type": f.resource_type, "logical_id": f.logical_id} for f in fhir],
    }


def fhir_rows(session: Session, rtype: str, limit: int = 100) -> list[dict[str, object]]:
    rows = (
        session.execute(
            select(FhirResource).where(FhirResource.resource_type == rtype).limit(limit)
        )
        .scalars()
        .all()
    )
    return [
        {"type": r.resource_type, "logical_id": r.logical_id, "version": r.version_id} for r in rows
    ]


def fhir_one(session: Session, rtype: str, logical_id: str) -> dict[str, object] | None:
    row = (
        session.execute(
            select(FhirResource)
            .where(FhirResource.resource_type == rtype, FhirResource.logical_id == logical_id)
            .order_by(FhirResource.version_id.desc())
        )
        .scalars()
        .first()
    )
    if row is None:
        return None
    return {
        "type": row.resource_type,
        "logical_id": row.logical_id,
        "payload": row.payload,
        "version": row.version_id,
        "profile": row.profile_declared or "",
        "sha256": row.payload_sha256,
        "created": row.created_at.isoformat() if row.created_at else "",
    }


def messages_rows(session: Session, limit: int = 100) -> list[dict[str, object]]:
    """Landed messages, newest first, with their staged-observation count."""
    rows = (
        session.execute(
            select(IngestMessage).order_by(IngestMessage.received_at.desc()).limit(limit)
        )
        .scalars()
        .all()
    )
    counts_stmt = select(StagedLabResult.raw_message_id, func.count()).group_by(
        StagedLabResult.raw_message_id
    )
    # Index the row instead of calling .tuples(): that method is deprecated in
    # SQLAlchemy 2.1, and dict() over Row objects does not type-check on 2.0.
    staged_counts: dict[uuid.UUID, int] = {
        row[0]: row[1] for row in session.execute(counts_stmt).all()
    }
    return [
        {
            "id": str(m.id),
            "control_id": m.external_control_id,
            "source": m.source_system,
            "channel": m.channel,
            "status": m.ingest_status,
            "bytes": m.byte_length,
            "received": m.received_at.isoformat() if m.received_at else "",
            "staged": staged_counts.get(m.id, 0),
        }
        for m in rows
    ]
