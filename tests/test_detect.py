"""Unit tests for instrument-file protocol detection (pure logic, no DB)."""

import pytest

from hios.ingest.detect import ASTM, HL7, detect_protocol

_MSH = "MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101000000||ORU^R01|D-1|P|2.5.1\r"
_H = "H|\\^&||D-2|SYNTH_LIS|||||||P|1\r"


def test_msh_is_detected_as_hl7() -> None:
    assert detect_protocol(_MSH + "PID|1||MRN-1\r") == HL7


def test_h_record_is_detected_as_astm() -> None:
    assert detect_protocol(_H + "P|1||MRN-1\rL|1|N\r") == ASTM


def test_lf_and_crlf_files_detect_identically() -> None:
    assert detect_protocol(_MSH.replace("\r", "\n")) == HL7
    assert detect_protocol(_H.replace("\r", "\r\n")) == ASTM


def test_leading_blank_records_are_skipped() -> None:
    assert detect_protocol("\r\n  \r" + _H) == ASTM


def test_leading_utf8_bom_is_tolerated() -> None:
    assert detect_protocol("\ufeff" + _MSH) == HL7
    assert detect_protocol("\ufeff" + _H) == ASTM


def test_astm_terminator_first_names_the_ordering_rule() -> None:
    with pytest.raises(ValueError, match="ASTM L record"):
        detect_protocol("L|1|N^^2160-0^Creatinine^LN|0.66|mg/dL|0\r")


def test_astm_result_first_names_the_ordering_rule() -> None:
    with pytest.raises(ValueError, match="ASTM R record"):
        detect_protocol("R|1|^^^718-7^Hemoglobin^LN|13.5|g/dL\r")


def test_hl7_segment_first_names_the_ordering_rule() -> None:
    with pytest.raises(ValueError, match="HL7 PID segment"):
        detect_protocol("PID|1||MRN-1\rOBX|1|NM|718-7||13.5|g/dL\r")


def test_unrecognised_and_empty_content_quote_what_was_seen() -> None:
    with pytest.raises(ValueError, match="unrecognised instrument format"):
        detect_protocol("not an instrument file\r")
    with pytest.raises(ValueError, match="unrecognised instrument format"):
        detect_protocol("   \r\n  ")
