"""Unit tests for the deterministic synthetic generator (no sockets, no DB)."""

from decimal import Decimal

import pytest

from hios.ingest.astm import parse_lis2a2
from hios.ingest.hl7 import parse_oru_r01
from hios.ingest.mllp import MllpFramingError, parse_msh_fields
from hios.simulator.generator import (
    ANALYTES,
    ASTM_MALFORMED_KINDS,
    BY_CODE,
    MALFORMED_KINDS,
    abnormal_flag,
    generate_astm_batch,
    generate_batch,
)


def test_same_seed_reproduces_payloads() -> None:
    a = generate_batch(12, seed=42, malformed_ratio=0.2)
    b = generate_batch(12, seed=42, malformed_ratio=0.2)
    assert [m.payload for m in a] == [m.payload for m in b]
    assert [m.kind for m in a] == [m.kind for m in b]


def test_different_seeds_differ() -> None:
    a = generate_batch(12, seed=42)
    b = generate_batch(12, seed=43)
    assert [m.payload for m in a] != [m.payload for m in b]


def test_control_ids_unique() -> None:
    batch = generate_batch(25, seed=7)
    ids = [m.control_id for m in batch]
    assert len(set(ids)) == len(ids)


def test_flags_and_ranges_derived_per_analyte() -> None:
    for m in generate_batch(30, seed=42, malformed_ratio=0.0):
        for r in parse_oru_r01(m.payload):
            a = BY_CODE[r.test_code]
            assert r.value_numeric is not None
            assert r.abnormal_flag == abnormal_flag(r.value_numeric, a)
            assert r.reference_range_text == f"{a.low}-{a.high}"


def test_ranges_vary_across_analytes() -> None:
    ranges = set()
    for m in generate_batch(30, seed=42, malformed_ratio=0.0):
        for r in parse_oru_r01(m.payload):
            ranges.add(r.reference_range_text)
    assert len(ranges) > 1
    assert ranges == {f"{a.low}-{a.high}" for a in ANALYTES} or ranges <= {
        f"{a.low}-{a.high}" for a in ANALYTES
    }


def test_spm_and_multi_obx_present() -> None:
    batch = generate_batch(20, seed=42, malformed_ratio=0.0)
    assert any(m.obx_count >= 2 for m in batch)
    for m in batch:
        for r in parse_oru_r01(m.payload):
            assert r.specimen_identifier == f"SPM-{m.control_id}"


def test_malformed_count_exact_and_kinds_labelled() -> None:
    batch = generate_batch(20, seed=5, malformed_ratio=0.25)
    malformed = [m for m in batch if m.kind != "normal"]
    assert len(malformed) == 5
    assert {m.kind for m in malformed} <= set(MALFORMED_KINDS)
    with pytest.raises(ValueError):
        generate_batch(5, malformed_ratio=1.5)


def _first_of_kind(kind: str):
    for seed in range(1, 40):
        for m in generate_batch(10, seed=seed, malformed_ratio=0.5):
            if m.kind == kind:
                return m
    raise AssertionError(f"kind {kind} not produced in scanned seeds")


def test_malformed_kinds_behave_as_labelled() -> None:
    bad_msh = _first_of_kind("bad_msh")
    with pytest.raises(MllpFramingError):
        parse_msh_fields(bad_msh.payload.encode("ascii"))

    missing_pid = _first_of_kind("missing_pid")
    assert all(r.patient_identifier == "" for r in parse_oru_r01(missing_pid.payload))

    non_numeric = _first_of_kind("non_numeric_nm")
    first = parse_oru_r01(non_numeric.payload)[0]
    assert first.value_numeric is None
    assert first.value_text == "n/a"

    bad_ts = _first_of_kind("bad_timestamp")
    assert all(r.observed_at is None for r in parse_oru_r01(bad_ts.payload))

    missing_obx = _first_of_kind("missing_obx")
    assert missing_obx.obx_count == 0
    assert parse_oru_r01(missing_obx.payload) == []


def test_abnormal_flag_boundaries() -> None:
    a = BY_CODE["718-7"]
    assert abnormal_flag(Decimal("12.0"), a) == "N"
    assert abnormal_flag(Decimal("11.9"), a) == "L"
    assert abnormal_flag(Decimal("16.1"), a) == "H"
    assert abnormal_flag(Decimal("6.9"), a) == "LL"
    assert abnormal_flag(Decimal("20.1"), a) == "HH"


def _first_astm_of_kind(kind: str):
    for seed in range(1, 40):
        for m in generate_astm_batch(10, seed=seed, malformed_ratio=0.5):
            if m.kind == kind:
                return m
    raise AssertionError(f"kind {kind} not produced in scanned seeds")


def test_astm_same_seed_reproduces_payloads() -> None:
    a = generate_astm_batch(12, seed=42, malformed_ratio=0.2)
    b = generate_astm_batch(12, seed=42, malformed_ratio=0.2)
    assert [m.payload for m in a] == [m.payload for m in b]
    assert [m.kind for m in a] == [m.kind for m in b]
    assert all(m.protocol == "astm" for m in a)


def test_astm_control_ids_unique_and_prefixed() -> None:
    batch = generate_astm_batch(25, seed=7)
    ids = [m.control_id for m in batch]
    assert len(set(ids)) == len(ids)
    assert all(i.startswith("ASTM-") for i in ids)


def test_astm_normal_messages_match_the_shared_domain() -> None:
    for m in generate_astm_batch(30, seed=42, malformed_ratio=0.0):
        for r in parse_lis2a2(m.payload):
            a = BY_CODE[r.test_code]
            assert r.value_numeric is not None
            assert r.abnormal_flag == abnormal_flag(r.value_numeric, a)
            assert r.reference_range_text == f"{a.low}-{a.high}"
            assert r.unit_code == a.unit
            assert r.test_code_system == "http://loinc.org"
            assert r.specimen_identifier == f"SPM-{m.control_id}"


def test_astm_malformed_count_exact_and_kinds_labelled() -> None:
    batch = generate_astm_batch(20, seed=5, malformed_ratio=0.25)
    malformed = [m for m in batch if m.kind != "normal"]
    assert len(malformed) == 5
    assert {m.kind for m in malformed} <= set(ASTM_MALFORMED_KINDS)
    with pytest.raises(ValueError):
        generate_astm_batch(5, malformed_ratio=1.5)


def test_astm_malformed_kinds_behave_as_labelled() -> None:
    missing_p = _first_astm_of_kind("missing_p")
    assert all(r.patient_identifier == "" for r in parse_lis2a2(missing_p.payload))

    non_numeric = _first_astm_of_kind("non_numeric_r")
    first = parse_lis2a2(non_numeric.payload)[0]
    assert first.value_numeric is None
    assert first.value_text == "n/a"

    bad_ts = _first_astm_of_kind("bad_timestamp")
    assert all(r.observed_at is None for r in parse_lis2a2(bad_ts.payload))

    missing_r = _first_astm_of_kind("missing_r")
    assert missing_r.obx_count == 0
    assert parse_lis2a2(missing_r.payload) == []

    unmapped = _first_astm_of_kind("unmapped_code")
    assert all(r.test_code_system == "" for r in parse_lis2a2(unmapped.payload))
