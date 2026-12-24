"""Protocol-neutral ingest contract and normalisers, shared by every wire parser.

Both the HL7 v2 path (hios.ingest.hl7) and the ASTM E1394 path (hios.ingest.astm)
produce the same StagedResultInput through the same normalisers, so one DQA gate
and one FHIR projection serve every protocol. Neither parser imports the other:
peers depend on this module, not on each other's internals.

Normalisation happens ONCE, here: OBX-11 / ASTM R-8 wire codes become curated
result_status words, LN/LOINC becomes the LOINC URI, and compact timestamps
become aware UTC datetimes.

Synthetic data only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

from hios.db.models import LOINC_SYSTEM

# OBX-11 / ASTM R-8 wire codes -> curated result_status vocabulary.
STATUS_MAP = {
    "F": "final",
    "C": "corrected",
    "P": "preliminary",
    "W": "withdrawn",
    "X": "cancelled",
    "": "final",  # absent status is treated as final for synthetic feeds
}

LOINC_SYSTEMS = {"LN", "LOINC"}


@dataclass(frozen=True)
class StagedResultInput:
    """One normalised observation, ready for idempotent staging.

    Mirrors the stg.lab_result columns the ingest edge can populate; the
    repository adds ids, disposition and timestamps.
    """

    source_locator: str
    patient_identifier: str
    test_code: str
    test_code_system: str
    result_status: str
    patient_assigning_authority: str | None = None
    patient_family_name: str | None = None
    patient_given_name: str | None = None
    patient_birth_date: date | None = None
    patient_sex: str | None = None
    placer_order_id: str | None = None
    filler_order_id: str | None = None
    specimen_identifier: str | None = None
    test_display: str | None = None
    value_numeric: Decimal | None = None
    value_text: str | None = None
    value_type: str | None = None
    unit_code: str | None = None
    reference_range_text: str | None = None
    abnormal_flag: str | None = None
    observed_at: datetime | None = None
    issued_at: datetime | None = None


_TS_OFFSET = re.compile(r"([+-])(\d{2})(\d{2})$")
_TS_FRACTIONAL = re.compile(r"\.\d+")


def parse_ts(value: str) -> datetime | None:
    """Parse a compact TS (YYYYMMDD[HHMMSS[.S...]][+/-ZZZZ]) into an aware UTC datetime.

    If a timezone offset is present, the local time is converted to UTC. If
    absent, the value is treated as UTC (synthetic data assumption). Fractional
    seconds are stripped — HL7 allows them but we don't store sub-second
    precision.
    """
    offset_match = _TS_OFFSET.search(value)
    offset_td: timedelta | None = None
    ts_body = value

    if offset_match is not None:
        sign = 1 if offset_match.group(1) == "+" else -1
        offset_td = timedelta(hours=int(offset_match.group(2)), minutes=int(offset_match.group(3)))
        if sign < 0:
            offset_td = -offset_td
        ts_body = value[: offset_match.start()]

    # Strip fractional seconds (.SSS...) before digit extraction.
    ts_body = _TS_FRACTIONAL.sub("", ts_body)

    digits = "".join(ch for ch in ts_body if ch.isdigit())
    if len(digits) < 8:
        return None
    year, month, day = int(digits[0:4]), int(digits[4:6]), int(digits[6:8])
    hour = int(digits[8:10]) if len(digits) >= 10 else 0
    minute = int(digits[10:12]) if len(digits) >= 12 else 0
    second = int(digits[12:14]) if len(digits) >= 14 else 0

    try:
        if offset_td is not None:
            local_dt = datetime(year, month, day, hour, minute, second, tzinfo=timezone(offset_td))
            return local_dt.astimezone(UTC)
        return datetime(year, month, day, hour, minute, second, tzinfo=UTC)
    except (ValueError, OverflowError):
        return None


def parse_date(value: str) -> date | None:
    """Parse a compact DT (YYYYMMDD) into a date."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def map_system(code_system: str) -> str:
    """Normalise LN/LOINC to the LOINC URI; preserve everything else verbatim.

    An absent or unknown system must stay absent/unknown so DQ-05 can detect it.
    Rewriting it to LOINC here would launder an unmapped vocabulary straight
    into the curated layer.
    """
    if code_system in LOINC_SYSTEMS:
        return LOINC_SYSTEM
    return code_system


def to_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError):
        return None


def map_status(code: str, locator: str) -> str:
    """Map a wire result-status code to a curated word.

    The empty code is treated as final for synthetic feeds (documented). Any
    other unmapped code is a contract breach: raise a controlled parse error
    rather than silently masking it as final.
    """
    if code in STATUS_MAP:
        return STATUS_MAP[code]
    raise ValueError(f"{locator}: unmapped OBX-11 result status {code!r}")
