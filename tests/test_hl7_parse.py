"""Unit tests for the ORU^R01 parser and its single-point normalisation."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from hios.ingest.hl7 import parse_date, parse_oru_r01, parse_ts

# OBR built from a field list so column positions cannot be miscounted:
# index 17 == OBR-18 (legacy specimen carrier); SPM-2 is the primary carrier.
_OBR_FIELDS = (
    ["1", "ORD-1", "FIL-1", "718-7^Hemoglobin^LN", "", "", "20260101000000"] + [""] * 10 + ["SPM-1"]
)
OBR_LINE = "OBR|" + "|".join(_OBR_FIELDS) + "\r"

VALID = (
    "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|C-1|P|2.5.1\r"
    "PID|1||MRN-123^^^SYNTH^MR||SYNTHETIC^Test^A||19800101|M\r"
    + OBR_LINE
    + "OBX|1|NM|718-7^Hemoglobin^LN||13.5|g/dL|12.0-16.0|N|||F||||20260101010000\r"
)


def test_valid_oru_maps_every_field() -> None:
    (r,) = parse_oru_r01(VALID)
    assert r.source_locator == "OBX-1"
    assert r.patient_identifier == "MRN-123"
    assert r.patient_assigning_authority == "SYNTH"
    assert r.patient_family_name == "SYNTHETIC"
    assert r.patient_given_name == "Test"
    assert r.patient_birth_date == parse_date("19800101")
    assert r.patient_sex == "M"
    assert r.placer_order_id == "ORD-1"
    assert r.filler_order_id == "FIL-1"
    assert r.specimen_identifier == "SPM-1"  # legacy OBR-18 fallback
    assert r.test_code == "718-7"
    assert r.test_code_system == "http://loinc.org"
    assert r.test_display == "Hemoglobin"
    assert r.value_numeric == Decimal("13.5")
    assert r.value_text is None
    assert r.unit_code == "g/dL"
    assert r.reference_range_text == "12.0-16.0"
    assert r.abnormal_flag == "N"
    assert r.result_status == "final"
    assert r.observed_at == datetime(2026, 1, 1, 0, 0, 0, tzinfo=UTC)
    assert r.issued_at == datetime(2026, 1, 1, 1, 0, 0, tzinfo=UTC)


def test_spm_specimen_id_takes_precedence_over_obr_carrier() -> None:
    payload = VALID.replace(OBR_LINE, OBR_LINE + "SPM|1|SPM-9^^^SYNTH\r")
    (r,) = parse_oru_r01(payload)
    assert r.specimen_identifier == "SPM-9"


def test_multi_obx_locators_share_context() -> None:
    payload = VALID + "OBX|2|NM|2951-2^Sodium^LN||140|mmol/L|135-145|N|||F\r"
    results = parse_oru_r01(payload)
    assert [r.source_locator for r in results] == ["OBX-1", "OBX-2"]
    assert all(r.patient_identifier == "MRN-123" for r in results)
    assert results[1].test_code == "2951-2"


def test_status_normalised_once_at_the_edge() -> None:
    for code, word in (
        ("F", "final"),
        ("C", "corrected"),
        ("P", "preliminary"),
        ("W", "withdrawn"),
        ("X", "cancelled"),
        ("", "final"),
    ):
        payload = VALID.replace("|||F||||", f"|||{code}||||")
        (r,) = parse_oru_r01(payload)
        assert r.result_status == word


def test_malformed_numeric_is_kept_as_text() -> None:
    payload = VALID.replace("||13.5|", "||not-a-number|")
    (r,) = parse_oru_r01(payload)
    assert r.value_numeric is None
    assert r.value_text == "not-a-number"


def test_empty_value_yields_no_value() -> None:
    payload = VALID.replace("||13.5|", "|||")
    (r,) = parse_oru_r01(payload)
    assert r.value_numeric is None
    assert r.value_text is None


def test_non_nm_value_type_is_text() -> None:
    payload = VALID.replace("OBX|1|NM|", "OBX|1|ST|").replace("||13.5|", "||see note|")
    (r,) = parse_oru_r01(payload)
    assert r.value_numeric is None
    assert r.value_text == "see note"


def test_missing_msh_raises() -> None:
    with pytest.raises(ValueError):
        parse_oru_r01("PID|1||MRN-1\r")


def test_no_obx_returns_empty_list() -> None:
    payload = VALID.split("OBX|")[0]
    assert parse_oru_r01(payload) == []


def test_ts_and_date_edge_cases() -> None:
    assert parse_ts("2026") is None
    assert parse_ts("20261301") is None  # month 13
    assert parse_date("20260230") is None  # Feb 30
    assert parse_ts("20260101") == datetime(2026, 1, 1, tzinfo=UTC)
    assert parse_ts("20260101010203") == datetime(2026, 1, 1, 1, 2, 3, tzinfo=UTC)


def test_crlf_payload_parses_identically_to_cr() -> None:
    (expected,) = parse_oru_r01(VALID)
    (actual,) = parse_oru_r01(VALID.replace("\r", "\r\n"))
    assert actual == expected


def test_lf_payload_parses_identically_to_cr() -> None:
    (expected,) = parse_oru_r01(VALID)
    (actual,) = parse_oru_r01(VALID.replace("\r", "\n"))
    assert actual == expected


def test_truncated_msh_raises_value_error_not_index_error() -> None:
    with pytest.raises(ValueError):
        parse_oru_r01("MSH")


def test_msh_with_separator_but_no_encoding_chars_is_tolerated() -> None:
    assert parse_oru_r01("MSH|") == []


def test_parse_ts_converts_positive_offset_to_utc() -> None:
    # 12:00 IST (+05:30) = 06:30 UTC
    result = parse_ts("20260101120000+0530")
    assert result == datetime(2026, 1, 1, 6, 30, 0, tzinfo=UTC)


def test_parse_ts_converts_negative_offset_to_utc() -> None:
    # 12:00 EST (-05:00) = 17:00 UTC
    result = parse_ts("20260101120000-0500")
    assert result == datetime(2026, 1, 1, 17, 0, 0, tzinfo=UTC)


def test_parse_ts_strips_fractional_seconds_before_converting() -> None:
    # Fractional seconds are allowed in HL7 TS but not stored.
    # 12:00:00.500 +05:30 still converts to 06:30:00 UTC.
    result = parse_ts("20260101120000.500+0530")
    assert result == datetime(2026, 1, 1, 6, 30, 0, tzinfo=UTC)


def test_new_obr_resets_specimen_context() -> None:
    obr2 = "OBR|2|ORD-2|FIL-2|2951-2^Sodium^LN|||20260101000000\r"
    payload = (
        VALID.replace(OBR_LINE, OBR_LINE + "SPM|1|SPM-1^^^SYNTH\r")
        + obr2
        + "OBX|2|NM|2951-2^Sodium^LN||140|mmol/L|135-145|N|||F\r"
    )
    first, second = parse_oru_r01(payload)
    assert first.specimen_identifier == "SPM-1"
    assert second.specimen_identifier is None
    assert second.filler_order_id == "FIL-2"


def test_new_pid_resets_order_and_specimen_context() -> None:
    pid2 = "PID|2||MRN-999^^^SYNTH^MR||OTHER^Patient||19900101|F\r"
    payload = VALID + pid2 + "OBX|2|NM|718-7^Hemoglobin^LN||14.0|g/dL|12.0-16.0|N|||F\r"
    first, second = parse_oru_r01(payload)
    assert first.patient_identifier == "MRN-123"
    assert first.filler_order_id == "FIL-1"
    assert second.patient_identifier == "MRN-999"
    assert second.filler_order_id is None
    assert second.specimen_identifier is None


def test_unknown_obx11_status_raises_parse_error() -> None:
    payload = VALID.replace("|||F||||", "|||Q||||")
    with pytest.raises(ValueError, match="unmapped OBX-11"):
        parse_oru_r01(payload)


def test_absent_code_system_is_not_laundered_into_loinc() -> None:
    payload = VALID.replace("718-7^Hemoglobin^LN", "718-7^Hemoglobin")
    (r,) = parse_oru_r01(payload)
    assert r.test_code_system == ""


def test_unknown_code_system_is_preserved_verbatim() -> None:
    payload = VALID.replace("^LN", "^LOCAL")
    (r,) = parse_oru_r01(payload)
    assert r.test_code_system == "LOCAL"
