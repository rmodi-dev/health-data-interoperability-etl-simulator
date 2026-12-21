"""FHIR R4B projection of curated core rows.

Maps CURATED words only (never raw HL7 codes) onto FHIR status vocabularies.
Declares an AU Core-inspired subset profile; this is NOT an AU Core conformance
claim (AU Core is R4-based; these are R4B-shaped lab resources).

Exact values live in core.lab_result (Numeric). The FHIR JSON payload carries
decimal literals produced by a serialization-only float conversion; no
arithmetic or comparison ever touches that float.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from hios.db.models import (
    UCUM_SYSTEM,
    FhirResource,
    LabOrder,
    LabResult,
    Patient,
    Specimen,
)

# Whitespace-free URN: meta.profile is a FHIR canonical (fhir-core Uri pattern ^\S*$).
# The honesty boundary lives in the module docstring, SYNTHETIC_NOTE and ADR 0007.
PROFILE_DECLARED = "urn:hios:profile:au-core-inspired-r4b-subset"

OBSERVATION_STATUS = {
    "final": "final",
    "corrected": "corrected",
    "preliminary": "preliminary",
    "withdrawn": "entered-in-error",
    "cancelled": "cancelled",
}

REPORT_STATUS = {
    "final": "final",
    "corrected": "corrected",
    "preliminary": "preliminary",
    "withdrawn": "cancelled",
    "cancelled": "cancelled",
}

GENDER = {"M": "male", "F": "female"}


class UnmappedStatusError(ValueError):
    """A curated result_status word has no FHIR status mapping.

    Projection runs after curation, so this signals a contract breach in the
    curated vocabulary rather than a data condition; it must fail loudly.
    """


def _fhir_status(mapping: dict[str, str], curated: str, resource_type: str) -> str:
    status = mapping.get(curated)
    if status is None:
        raise UnmappedStatusError(f"{resource_type}: unmapped curated result_status {curated!r}")
    return status


def _iso(value: datetime | date | None) -> str | None:
    return value.isoformat() if value is not None else None


def _quantity(value: Decimal, unit: str) -> dict[str, Any]:
    return {
        "value": float(value),  # serialization-only; exact value stays in core
        "unit": unit,
        "system": UCUM_SYSTEM,
        "code": unit,
    }


def canonical_json(payload: dict[str, Any]) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def payload_sha256(payload: dict[str, Any]) -> str:
    return hashlib.sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def project_patient(patient: Patient) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Patient",
        "id": str(patient.id),
        "meta": {"versionId": "1", "profile": [PROFILE_DECLARED]},
        "identifier": [{"system": patient.identifier_system, "value": patient.identifier_value}],
    }
    name: dict[str, Any] = {}
    if patient.family_name:
        name["family"] = patient.family_name
    if patient.given_name:
        name["given"] = [patient.given_name]
    if name:
        resource["name"] = [name]
    if patient.sex in GENDER:
        resource["gender"] = GENDER[patient.sex]
    if patient.birth_date is not None:
        resource["birthDate"] = _iso(patient.birth_date)
    return resource


def project_specimen(specimen: Specimen, patient: Patient) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Specimen",
        "id": str(specimen.id),
        "meta": {"versionId": "1", "profile": [PROFILE_DECLARED]},
        "identifier": [{"value": specimen.specimen_identifier}],
        "subject": {"reference": f"Patient/{patient.id}"},
    }
    if specimen.collected_at is not None:
        resource["collection"] = {"collectedDateTime": _iso(specimen.collected_at)}
    return resource


def project_observation(
    result: LabResult, patient: Patient, specimen: Specimen | None
) -> dict[str, Any]:
    resource: dict[str, Any] = {
        "resourceType": "Observation",
        "id": str(result.id),
        "meta": {"versionId": "1", "profile": [PROFILE_DECLARED]},
        "status": _fhir_status(OBSERVATION_STATUS, result.result_status, "Observation"),
        "code": {
            "coding": [
                {
                    "system": result.test_code_system,
                    "code": result.test_code,
                    "display": result.test_display,
                }
            ]
        },
        "subject": {"reference": f"Patient/{patient.id}"},
        "effectiveDateTime": _iso(result.observed_at),
    }
    if specimen is not None:
        resource["specimen"] = {"reference": f"Specimen/{specimen.id}"}
    if result.issued_at is not None:
        resource["issued"] = _iso(result.issued_at)
    if result.value_numeric is not None:
        resource["valueQuantity"] = _quantity(result.value_numeric, result.unit_code or "1")
    elif result.value_text is not None:
        resource["valueString"] = result.value_text
    if result.abnormal_flag:
        resource["interpretation"] = [{"text": result.abnormal_flag}]
    if result.reference_low is not None and result.reference_high is not None:
        unit = result.unit_code or "1"
        resource["referenceRange"] = [
            {
                "low": _quantity(result.reference_low, unit),
                "high": _quantity(result.reference_high, unit),
            }
        ]
    return resource


def project_report(result: LabResult, order: LabOrder, patient: Patient) -> dict[str, Any]:
    if order.panel_code:
        coding: dict[str, Any] = {
            "system": order.panel_code_system or result.test_code_system,
            "code": order.panel_code,
        }
    else:
        coding = {
            "system": result.test_code_system,
            "code": result.test_code,
            "display": result.test_display,
        }
    return {
        "resourceType": "DiagnosticReport",
        "id": f"report-{result.id}",
        "meta": {"versionId": "1", "profile": [PROFILE_DECLARED]},
        "status": _fhir_status(REPORT_STATUS, result.result_status, "DiagnosticReport"),
        "code": {"coding": [coding]},
        "subject": {"reference": f"Patient/{patient.id}"},
        "effectiveDateTime": _iso(result.observed_at),
        "result": [{"reference": f"Observation/{result.id}"}],
    }


def publish_result(session: Session, result_id: uuid.UUID) -> dict[str, int]:
    """Project one core result into up to four FHIR resources, idempotently.

    Immutable-snapshot contract (ADR 0008): each curated result is a snapshot at
    version 1; a correction is a new core result, hence a new Observation/report
    logical id, never a rewrite of an existing payload.
    """
    result = session.get(LabResult, result_id)
    if result is None:
        raise LookupError(f"core result {result_id} not found")
    patient = session.get(Patient, result.patient_id)
    order = session.get(LabOrder, result.lab_order_id)
    if patient is None or order is None:
        raise LookupError("core result lacks patient/order linkage")
    specimen = session.get(Specimen, result.specimen_id) if result.specimen_id else None

    resources: list[tuple[str, str, dict[str, Any]]] = [
        ("Patient", str(patient.id), project_patient(patient)),
        ("Observation", str(result.id), project_observation(result, patient, specimen)),
        ("DiagnosticReport", f"report-{result.id}", project_report(result, order, patient)),
    ]
    if specimen is not None:
        resources.insert(1, ("Specimen", str(specimen.id), project_specimen(specimen, patient)))

    created = 0
    for rtype, logical_id, payload in resources:
        stmt = (
            pg_insert(FhirResource)
            .values(
                id=uuid.uuid4(),
                resource_type=rtype,
                logical_id=logical_id,
                version_id="1",
                core_lab_result_id=result.id,
                payload=payload,
                payload_sha256=payload_sha256(payload),
                profile_declared=PROFILE_DECLARED,
            )
            .on_conflict_do_nothing(index_elements=["resource_type", "logical_id", "version_id"])
            .returning(FhirResource.id)
        )
        if session.execute(stmt).scalar_one_or_none() is not None:
            created += 1
    session.flush()
    return {"resources": len(resources), "created": created, "existing": len(resources) - created}


def publish_core(session: Session) -> dict[str, int]:
    """Publish every curated result. Never commits; caller owns the boundary."""
    ids = session.execute(select(LabResult.id)).scalars().all()
    created = existing = 0
    for rid in ids:
        out = publish_result(session, rid)
        created += out["created"]
        existing += out["existing"]
    return {"results": len(ids), "created": created, "existing": existing}
