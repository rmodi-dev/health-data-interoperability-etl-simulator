"""Unit tests for the committed golden-replay corpus (no DB, no sockets)."""

import pytest

from hios.ingest.astm import AstmFramingError, parse_lis2a2, unwrap_frame, wrap_frame
from hios.ingest.hl7 import parse_oru_r01
from hios.replay import CASES, FIXTURES, CaseOutcome, load_fixture, problems


def test_every_case_fixture_exists_and_normalises_to_cr() -> None:
    for case in CASES:
        assert (FIXTURES / case.fixture).is_file(), case.fixture
        text = load_fixture(case.fixture)
        assert text.strip(), case.fixture
        assert "\n" not in text, case.fixture


def test_case_table_is_well_formed() -> None:
    names = [c.name for c in CASES]
    assert len(set(names)) == len(names)
    for case in CASES:
        assert case.protocol in {"hl7", "astm"}
        assert case.expect_disposition in {"passed", "quarantined", "rejected"}
        if case.expect_disposition == "rejected":
            assert case.expect_rules == ()


def test_valid_fixtures_parse_to_one_clean_record() -> None:
    (hl7_record,) = parse_oru_r01(load_fixture("hl7_valid.hl7"))
    (astm_record,) = parse_lis2a2(load_fixture("astm_valid.astm"))
    for record in (hl7_record, astm_record):
        assert record.test_code_system == "http://loinc.org"
        assert record.unit_code == "g/dL"
        assert record.reference_range_text == "12.0-16.0"
        assert record.result_status == "final"
        assert record.observed_at is not None
        assert record.issued_at is not None
        assert record.issued_at > record.observed_at


def test_inverted_fixture_really_is_inverted() -> None:
    (record,) = parse_oru_r01(load_fixture("hl7_inverted.hl7"))
    assert record.observed_at is not None
    assert record.issued_at is not None
    assert record.issued_at < record.observed_at


def test_unmapped_fixture_carries_no_code_system() -> None:
    (record,) = parse_oru_r01(load_fixture("hl7_unmapped.hl7"))
    assert record.test_code_system == ""


def test_bad_checksum_case_is_rejected_by_the_framing_layer() -> None:
    frame = bytearray(wrap_frame(load_fixture("astm_valid.astm")))
    frame[-3] = ord("0") if frame[-3] != ord("0") else ord("1")
    with pytest.raises(AstmFramingError, match="checksum mismatch"):
        unwrap_frame(bytes(frame))


def test_problems_is_empty_for_a_matching_outcome() -> None:
    case = CASES[0]
    outcome = CaseOutcome(case.name, "passed", (), True, 4)
    assert problems(case, outcome) == ()


def test_problems_flags_disposition_rules_and_missing_fhir() -> None:
    case = CASES[0]
    outcome = CaseOutcome(case.name, "quarantined", ("DQ-05",), True, 0)
    found = problems(case, outcome)
    assert any("disposition" in p for p in found)
    assert any("rules" in p for p in found)
    assert any("no FHIR resource" in p for p in found)
