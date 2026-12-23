"""Unit tests for the nine DQA rules and the value utilities (no database)."""

import uuid
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from hios.db.models import LOINC_SYSTEM, StagedLabResult
from hios.dq.rules import evaluate, verdict
from hios.values import compatible_flags, parse_reference_range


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
        ({"issued_at": datetime(2025, 1, 1, tzinfo=UTC)}, "DQ-07"),
        ({"value_type": "NM", "value_numeric": None, "value_text": "n/a"}, "DQ-08"),
        ({"unit_code": None}, "DQ-09"),
    ],
)
def test_rule_fires(overrides: dict[str, object], rule: str) -> None:
    codes = [f.rule_code for f in evaluate(_row(**overrides))]
    assert rule in codes


def test_clean_row_yields_no_findings() -> None:
    assert evaluate(_row()) == []


def test_critical_flag_below_range_is_not_a_finding() -> None:
    assert evaluate(_row(value_numeric=Decimal("6.0"), abnormal_flag="LL")) == []
    assert evaluate(_row(value_numeric=Decimal("25.0"), abnormal_flag="HH")) == []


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


def test_compatible_flags_include_critical_variants() -> None:
    low, high = Decimal("12.0"), Decimal("16.0")
    assert compatible_flags(Decimal("12.0"), low, high) == frozenset({"N"})
    assert compatible_flags(Decimal("11.9"), low, high) == frozenset({"L", "LL"})
    assert compatible_flags(Decimal("6.0"), low, high) == frozenset({"L", "LL"})
    assert compatible_flags(Decimal("16.1"), low, high) == frozenset({"H", "HH"})
    assert compatible_flags(Decimal("25.0"), low, high) == frozenset({"H", "HH"})


def test_temporal_consistency_metadata_and_boundary() -> None:
    inverted = evaluate(_row(issued_at=datetime(2025, 12, 31, tzinfo=UTC)))
    (finding,) = [f for f in inverted if f.rule_code == "DQ-07"]
    assert finding.severity == "error"
    assert finding.dama_dimension == "consistency"
    assert verdict(inverted) == "quarantined"
    equal = evaluate(_row(issued_at=datetime(2026, 1, 1, tzinfo=UTC)))
    assert all(f.rule_code != "DQ-07" for f in equal)


def test_malformed_numeric_is_warning_and_st_text_is_clean() -> None:
    fell_back = evaluate(_row(value_type="NM", value_numeric=None, value_text="n/a"))
    (finding,) = [f for f in fell_back if f.rule_code == "DQ-08"]
    assert finding.severity == "warning"
    assert finding.dama_dimension == "validity"
    assert verdict(fell_back) == "passed"
    genuine_text = evaluate(_row(value_type="ST", value_numeric=None, value_text="see note"))
    assert all(f.rule_code != "DQ-08" for f in genuine_text)


def test_numeric_plausibility_warns_on_missing_unit_or_range() -> None:
    no_unit = evaluate(_row(unit_code=None))
    (f1,) = [f for f in no_unit if f.rule_code == "DQ-09"]
    assert f1.severity == "warning"
    assert f1.dama_dimension == "completeness"
    assert f1.field_name == "unit_code"
    no_range = evaluate(_row(reference_range_text=None))
    (f2,) = [f for f in no_range if f.rule_code == "DQ-09"]
    assert f2.field_name == "reference_range_text"
    assert verdict(no_range) == "passed"
    assert all(f.rule_code != "DQ-09" for f in evaluate(_row()))
