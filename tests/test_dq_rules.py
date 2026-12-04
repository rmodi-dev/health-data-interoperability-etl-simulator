"""Unit tests for the six DQA rules and the value utilities (no database)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from hios.db.models import LOINC_SYSTEM, StagedLabResult
from hios.dq.rules import evaluate, verdict
from hios.values import expected_flag, parse_reference_range


def _row(**overrides: object) -> StagedLabResult:
    base: dict[str, object] = {
        "raw_message_id": uuid.uuid4(),
        "source_locator": "OBX-1",
        "patient_identifier": "MRN-1",
        "test_code": "718-7",
        "test_code_system": LOINC_SYSTEM,
        "result_status": "final",
        "filler_order_id": "F-1",
        "observed_at": datetime(2026, 1, 1, tzinfo=UTC),
        "value_numeric": Decimal("13.5"),
        "reference_range_text": "12.0-16.0",
        "abnormal_flag": "N",
        "unit_code": "g/dL",
    }
    base.update(overrides)
    return StagedLabResult(**base)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("overrides", "rule"),
    [
        ({"patient_identifier": ""}, "DQ-01"),
        ({"filler_order_id": None}, "DQ-02"),
        ({"observed_at": None}, "DQ-03"),
        ({"value_numeric": None, "value_text": None}, "DQ-04"),
        ({"test_code_system": "http://example.org/codes"}, "DQ-05"),
        ({"abnormal_flag": "H"}, "DQ-06"),
    ],
)
def test_rule_fires(overrides: dict[str, object], rule: str) -> None:
    codes = [f.rule_code for f in evaluate(_row(**overrides))]
    assert rule in codes


def test_clean_row_yields_no_findings() -> None:
    assert evaluate(_row()) == []


def test_verdict_warning_only_passes() -> None:
    findings = evaluate(_row(abnormal_flag="H"))
    assert [f.severity for f in findings] == ["warning"]
    assert verdict(findings) == "passed"


def test_verdict_error_quarantines() -> None:
    assert verdict(evaluate(_row(patient_identifier=""))) == "quarantined"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("12.0-16.0", (Decimal("12.0"), Decimal("16.0"))),
        ("16.0-12.0", (None, None)),
        ("abc-def", (None, None)),
        (None, (None, None)),
    ],
)
def test_parse_reference_range(text: str | None, expected: tuple[object, object]) -> None:
    assert parse_reference_range(text) == expected


def test_expected_flag_boundaries() -> None:
    low, high = Decimal("12.0"), Decimal("16.0")
    assert expected_flag(Decimal("12.0"), low, high) == "N"
    assert expected_flag(Decimal("11.9"), low, high) == "L"
    assert expected_flag(Decimal("16.1"), low, high) == "H"
