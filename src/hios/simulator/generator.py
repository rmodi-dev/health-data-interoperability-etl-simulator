"""Deterministic synthetic ORU^R01 generator (pure logic: no sockets, no DB).

generate_batch(count, seed, malformed_ratio) reproduces byte-identical payloads
for the same arguments. Malformed messages are labelled by kind so downstream
DQA rules and evidence transcripts can attribute them explicitly.
"""

from __future__ import annotations

import random
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)
PANEL_CODE = "58410-2"
PANEL_DISPLAY = "CBC panel"

MALFORMED_KINDS = ("bad_msh", "missing_pid", "non_numeric_nm", "bad_timestamp", "missing_obx")


@dataclass(frozen=True)
class Analyte:
    code: str
    display: str
    unit: str
    low: Decimal
    high: Decimal
    crit_low: Decimal
    crit_high: Decimal


# Synthetic catalogue: real LOINC codes, plausible units, invented ranges.
ANALYTES: tuple[Analyte, ...] = (
    Analyte(
        "718-7",
        "Hemoglobin",
        "g/dL",
        Decimal("12.0"),
        Decimal("16.0"),
        Decimal("7.0"),
        Decimal("20.0"),
    ),
    Analyte(
        "2160-0",
        "Creatinine",
        "mg/dL",
        Decimal("0.6"),
        Decimal("1.3"),
        Decimal("0.2"),
        Decimal("5.0"),
    ),
    Analyte(
        "2951-2", "Sodium", "mmol/L", Decimal("135"), Decimal("145"), Decimal("120"), Decimal("160")
    ),
    Analyte(
        "2823-3",
        "Potassium",
        "mmol/L",
        Decimal("3.5"),
        Decimal("5.1"),
        Decimal("2.5"),
        Decimal("6.5"),
    ),
    Analyte(
        "2345-7", "Glucose", "mg/dL", Decimal("70"), Decimal("99"), Decimal("40"), Decimal("400")
    ),
)

BY_CODE = {a.code: a for a in ANALYTES}


def abnormal_flag(value: Decimal, analyte: Analyte) -> str:
    """Derive OBX-8 from value-versus-range. Never randomised."""
    if value < analyte.crit_low:
        return "LL"
    if value > analyte.crit_high:
        return "HH"
    if value < analyte.low:
        return "L"
    if value > analyte.high:
        return "H"
    return "N"


@dataclass(frozen=True)
class GeneratedMessage:
    control_id: str
    payload: str
    kind: str  # "normal" or one of MALFORMED_KINDS
    obx_count: int


def _sample_value(rng: random.Random, a: Analyte) -> Decimal:
    roll = rng.random()
    if roll < 0.6:
        v = rng.uniform(float(a.low), float(a.high))
    elif roll < 0.85:
        if rng.random() < 0.5:
            v = rng.uniform(float(a.crit_low), float(a.low))
        else:
            v = rng.uniform(float(a.high), float(a.crit_high))
    elif rng.random() < 0.5:
        v = rng.uniform(float(a.crit_low) * 0.6, float(a.crit_low))
    else:
        v = rng.uniform(float(a.crit_high), float(a.crit_high) * 1.4)
    return Decimal(str(round(v, 2)))


def _ts(moment: datetime) -> str:
    return moment.strftime("%Y%m%d%H%M%S")


def generate_batch(
    count: int = 10, seed: int = 42, malformed_ratio: float = 0.1
) -> list[GeneratedMessage]:
    """Build `count` messages; exactly round(count*ratio) are malformed, labelled."""
    if count < 0:
        raise ValueError("count must be >= 0")
    if not 0.0 <= malformed_ratio <= 1.0:
        raise ValueError("malformed_ratio must be within [0, 1]")
    rng = random.Random(seed)
    n_malformed = min(count, int(round(count * malformed_ratio)))
    malformed_indices = set(rng.sample(range(count), n_malformed)) if n_malformed else set()

    pool_size = max(1, count // 3)
    patients = [
        (
            f"MRN-{rng.randint(100000, 999999)}",
            f"Case{n:04d}",
            f"{rng.randint(1950, 2005)}{rng.randint(1, 12):02d}{rng.randint(1, 28):02d}",
            rng.choice("MF"),
        )
        for n in range(pool_size)
    ]

    batch: list[GeneratedMessage] = []
    for i in range(count):
        kind = rng.choice(MALFORMED_KINDS) if i in malformed_indices else "normal"
        mrn, given, birth, sex = patients[i % pool_size]
        chosen = rng.sample(list(ANALYTES), rng.randint(1, 3))
        observed = BASE_TIME + timedelta(minutes=7 * i)
        issued = observed + timedelta(hours=1)
        control_id = f"SIM-{seed:06d}-{i:05d}"

        msh = (
            f"MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|{_ts(observed)}"
            f"||ORU^R01|{control_id}|P|2.5.1"
        )
        pid = f"PID|1||{mrn}^^^SYNTH^MR||SYNTHETIC^{given}||{birth}|{sex}"
        obr = (
            f"OBR|1|ORD-{control_id}|FIL-{control_id}|{PANEL_CODE}^{PANEL_DISPLAY}^LN"
            f"|||{_ts(observed)}"
        )
        spm = f"SPM|1|SPM-{control_id}^^^SYNTH"
        obx_lines = []
        for j, a in enumerate(chosen, start=1):
            value = _sample_value(rng, a)
            obx_lines.append(
                f"OBX|{j}|NM|{a.code}^{a.display}^LN||{value}|{a.unit}"
                f"|{a.low}-{a.high}|{abnormal_flag(value, a)}|||F||||{_ts(issued)}"
            )

        if kind == "bad_msh":
            msh = "MSH|^~\\&|SYNTH_LIS|LAB"
        segments = [msh]
        if kind != "missing_pid":
            segments.append(pid)
        if kind == "bad_timestamp":
            obr = obr.replace(f"|||{_ts(observed)}", "|||not-a-date")
        segments.append(obr)
        segments.append(spm)
        if kind != "missing_obx":
            if kind == "non_numeric_nm" and obx_lines:
                head, _, tail = obx_lines[0].partition("||")
                _, sep, rest = tail.partition("|")
                obx_lines[0] = head + "||n/a" + sep + rest
            segments.extend(obx_lines)

        payload = "\r".join(segments) + "\r"
        batch.append(
            GeneratedMessage(
                control_id=control_id,
                payload=payload,
                kind=kind,
                obx_count=sum(1 for s in segments if s.startswith("OBX|")),
            )
        )
    return batch
