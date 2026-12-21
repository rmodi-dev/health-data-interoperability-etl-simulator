"""Unit tests for the R4B projection mapping (no database)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

from hios.db.models import UCUM_SYSTEM, LabResult, Patient, Specimen
from hios.fhir.r4b import (
    OBSERVATION_STATUS,
    PROFILE_DECLARED,
    REPORT_STATUS,
    _quantity,
    project_observation,
    project_patient,
)

CURATED = ("final", "corrected", "preliminary", "withdrawn", "cancelled")


def test_status_maps_cover_the_curated_vocabulary() -> None:
    assert set(OBSERVATION_STATUS) == set(CURATED)
    assert set(REPORT_STATUS) == set(CURATED)
    assert OBSERVATION_STATUS["withdrawn"] == "entered-in-error"
    assert REPORT_STATUS["withdrawn"] == "cancelled"


def test_quantity_is_serialisation_only_and_roundtrips() -> None:
    q = _quantity(Decimal("13.500000"), "g/dL")
    assert Decimal(str(q["value"])) == Decimal("13.5")
    assert q["unit"] == "g/dL"
    assert q["system"] == UCUM_SYSTEM


def _patient() -> Patient:
    return Patient(
        id=uuid.uuid4(),
        identifier_system="urn:hios:synthetic:mrn",
        identifier_value="MRN-1",
        family_name="SYNTHETIC",
        given_name="Test",
        sex="M",
    )


def _result(patient: Patient) -> LabResult:
    return LabResult(
        id=uuid.uuid4(),
        staged_result_id=uuid.uuid4(),
        patient_id=patient.id,
        lab_order_id=uuid.uuid4(),
        test_code="718-7",
        test_code_system="http://loinc.org",
        test_display="Hemoglobin",
        value_numeric=Decimal("13.5"),
        unit_code="g/dL",
        result_status="final",
        observed_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def test_patient_resource_carries_identifier_and_gender() -> None:
    p = project_patient(_patient())
    assert p["resourceType"] == "Patient"
    assert p["gender"] == "male"
    assert p["identifier"][0]["value"] == "MRN-1"
    assert p["meta"]["profile"] == [PROFILE_DECLARED]


def test_observation_maps_curated_word_and_references() -> None:
    patient = _patient()
    specimen = Specimen(id=uuid.uuid4(), lab_order_id=uuid.uuid4(), specimen_identifier="SPM-1")
    obs = project_observation(_result(patient), patient, specimen)
    assert obs["status"] == "final"
    assert obs["subject"]["reference"] == f"Patient/{patient.id}"
    assert obs["specimen"]["reference"] == f"Specimen/{specimen.id}"
    assert obs["valueQuantity"]["unit"] == "g/dL"


def test_observation_reference_range_is_a_ucum_quantity_pair() -> None:
    patient = _patient()
    result = _result(patient)
    result.reference_low = Decimal("12.000000")
    result.reference_high = Decimal("16.000000")
    obs = project_observation(result, patient, None)
    (rr,) = obs["referenceRange"]
    assert set(rr) == {"low", "high"}
    for bound, exact in (("low", Decimal("12.0")), ("high", Decimal("16.0"))):
        quantity = rr[bound]
        assert set(quantity) == {"value", "unit", "system", "code"}
        assert Decimal(str(quantity["value"])) == exact
        assert quantity["unit"] == "g/dL"
        assert quantity["system"] == UCUM_SYSTEM
        assert quantity["code"] == "g/dL"
