"""Unit tests for E1381 framing and the declared E1394 subset (no DB, no sockets)."""

from datetime import UTC, datetime
from decimal import Decimal

import pytest

from hios.ingest.astm import (
    AstmFramingError,
    checksum,
    parse_header,
    parse_lis2a2,
    split_frames,
    unwrap_frame,
    wrap_frame,
)

MESSAGE = (
    "H|\\^&||ASTM-TEST-1|SYNTH_LIS|||||||P|1\r"
    "P|1||MRN-123||SYNTHETIC^Test||19800101|M\r"
    "O|1|SPM-1||^^^718-7^Hemoglobin^LN|||20260101000000\r"
    "R|1|^^^718-7^Hemoglobin^LN|13.5|g/dL|12.0-16.0|N||F||||20260101010000\r"
    "L|1|N\r"
)


def test_checksum_is_modulo_256_uppercase_hex() -> None:
    assert checksum(b"1") == "31"  # ord('1') == 0x31
    assert checksum(bytes([255])) == "FF"
    assert checksum(bytes([200, 200])) == "90"  # 400 % 256 == 144


def test_wrap_unwrap_roundtrips_the_message() -> None:
    assert unwrap_frame(wrap_frame(MESSAGE)) == MESSAGE


def test_corrupted_checksum_is_rejected() -> None:
    frame = bytearray(wrap_frame(MESSAGE))
    frame[-3] = ord("0") if frame[-3] != ord("0") else ord("1")
    with pytest.raises(AstmFramingError, match="checksum mismatch"):
        unwrap_frame(bytes(frame))


def test_frame_without_stx_is_rejected() -> None:
    with pytest.raises(AstmFramingError, match="STX"):
        unwrap_frame(wrap_frame(MESSAGE)[1:])


def test_split_frames_yields_each_complete_message() -> None:
    stream = wrap_frame(MESSAGE, frame_number=1) + wrap_frame(MESSAGE, frame_number=2)
    assert list(split_frames(stream)) == [MESSAGE, MESSAGE]


def test_parse_maps_the_declared_subset() -> None:
    (r,) = parse_lis2a2(MESSAGE)
    assert r.source_locator == "R-1"
    assert r.patient_identifier == "MRN-123"
    assert r.patient_family_name == "SYNTHETIC"
    assert r.patient_given_name == "Test"
    assert r.patient_birth_date == datetime(1980, 1, 1).date()
    assert r.patient_sex == "M"
    assert r.filler_order_id == "SPM-1"
    assert r.specimen_identifier == "SPM-1"
    assert r.test_code == "718-7"
    assert r.test_code_system == "http://loinc.org"
    assert r.test_display == "Hemoglobin"
    assert r.value_numeric == Decimal("13.5")
    assert r.value_text is None
    assert r.value_type is None  # ASTM declares no value type
    assert r.unit_code == "g/dL"
    assert r.reference_range_text == "12.0-16.0"
    assert r.abnormal_flag == "N"
    assert r.result_status == "final"
    assert r.observed_at == datetime(2026, 1, 1, tzinfo=UTC)
    assert r.issued_at == datetime(2026, 1, 1, 1, tzinfo=UTC)


def test_absent_coding_system_stays_absent_for_dq_05() -> None:
    (r,) = parse_lis2a2(MESSAGE.replace("^Hemoglobin^LN", "^Hemoglobin"))
    assert r.test_code_system == ""


def test_unknown_result_status_raises_a_controlled_error() -> None:
    with pytest.raises(ValueError, match="unmapped OBX-11"):
        parse_lis2a2(MESSAGE.replace("|N||F|", "|N||Q|"))


def test_header_exposes_control_id_and_sender() -> None:
    header = parse_header(MESSAGE)
    assert header.control_id == "ASTM-TEST-1"
    assert header.sender == "SYNTH_LIS"


def test_header_without_control_id_or_h_record_is_rejected() -> None:
    with pytest.raises(AstmFramingError, match="no message control id"):
        parse_header(MESSAGE.replace("|ASTM-TEST-1|", "||"))
    with pytest.raises(AstmFramingError, match="no H record"):
        parse_header(MESSAGE.split("\r", 1)[1])
