"""HL7 v2 ER7 parser: ORU^R01 -> StagedResultInput records.

Hand-rolled tokenizer: pure string logic, no database, no sockets, no hl7apy.
The parser owns its output contract (StagedResultInput); the repository layer
imports it when staging rows.

Normalisation happens ONCE here: OBX-11 codes become curated result_status
words. Downstream FHIR projection maps curated words, never raw HL7 codes.

Synthetic data only.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any

from hios.db.models import LOINC_SYSTEM

DEFAULT_FIELD_SEP = "|"
DEFAULT_COMP_SEP = "^"
DEFAULT_SUB_SEP = "&"

# OBX-2 value types that carry a numeric observation.
NUMERIC_TYPES = {"NM"}

# OBX-11 status codes -> curated result_status vocabulary (single normalisation).
_STATUS_MAP = {
    "F": "final",
    "C": "corrected",
    "P": "preliminary",
    "W": "withdrawn",
    "X": "cancelled",
    "": "final",  # absent status is treated as final for synthetic feeds
}

_LOINC_SYSTEMS = {"LN", "LOINC"}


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


def _field(fields: list[str], index: int) -> str:
    """Safe 0-based field access (HL7 field numbers are 1-based)."""
    return fields[index] if index < len(fields) else ""


def _component(value: str, index: int, comp_sep: str) -> str:
    parts = value.split(comp_sep)
    return parts[index] if index < len(parts) else ""


def _split_segments(payload: str) -> list[str]:
    return [seg for seg in payload.split("\r") if seg.strip()]


def _encoding(payload: str) -> tuple[str, str, str]:
    """Return (field_sep, comp_sep, sub_sep) from the MSH header."""
    if not payload.startswith("MSH"):
        raise ValueError("payload does not start with an MSH segment")
    if len(payload) < 4:
        raise ValueError("MSH header is truncated: missing field separator (MSH-1)")
    field_sep = payload[3]
    enc = payload[4:8]
    comp_sep = enc[0] if len(enc) >= 1 else DEFAULT_COMP_SEP
    sub_sep = enc[3] if len(enc) >= 4 else DEFAULT_SUB_SEP
    return field_sep, comp_sep, sub_sep


_TS_OFFSET = re.compile(r"([+-])(\d{2})(\d{2})$")
_TS_FRACTIONAL = re.compile(r"\.\d+")


def parse_ts(value: str) -> datetime | None:
    """Parse an HL7 TS (YYYYMMDD[HHMMSS[.S...]][+/-ZZZZ]) into an aware UTC datetime.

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
    """Parse an HL7 DT (YYYYMMDD) into a date."""
    digits = "".join(ch for ch in value if ch.isdigit())
    if len(digits) < 8:
        return None
    try:
        return date(int(digits[0:4]), int(digits[4:6]), int(digits[6:8]))
    except ValueError:
        return None


def _map_system(code_system: str) -> str:
    """Normalise LN/LOINC to the LOINC URI; preserve everything else verbatim.

    An absent or unknown system must stay absent/unknown so DQ-05 can detect it.
    Rewriting it to LOINC here would launder an unmapped vocabulary straight
    into the curated layer.
    """
    if code_system in _LOINC_SYSTEMS:
        return LOINC_SYSTEM
    return code_system


def _to_decimal(value: str) -> Decimal | None:
    try:
        return Decimal(value)
    except (InvalidOperation, ValueError):
        return None


def _map_status(code: str, locator: str) -> str:
    """Map an OBX-11 result-status code to a curated word.

    The empty code is treated as final for synthetic feeds (documented). Any
    other unmapped code is a contract breach: raise a controlled parse error
    rather than silently masking it as final.
    """
    if code in _STATUS_MAP:
        return _STATUS_MAP[code]
    raise ValueError(f"{locator}: unmapped OBX-11 result status {code!r}")


def parse_oru_r01(payload: str) -> list[StagedResultInput]:
    """Parse an ORU^R01 ER7 message into one StagedResultInput per OBX.

    PID/OBR context is attached to each OBX that follows it, matching ORU^R01
    segment ordering. Returns [] for a message with no OBX segments.

    Line endings are normalised to CR first so CRLF/LF payloads (editors, HTTP
    uploads, fixtures) parse identically to wire CR-terminated ER7.
    """
    payload = payload.replace("\r\n", "\r").replace("\n", "\r")
    field_sep, comp_sep, _sub_sep = _encoding(payload)

    patient: dict[str, Any] = {}
    order: dict[str, Any] = {}
    specimen: dict[str, Any] = {}
    results: list[StagedResultInput] = []

    for segment in _split_segments(payload):
        seg_id = segment[:3]
        fields = segment[4:].split(field_sep)

        if seg_id == "PID":
            # A new patient starts a fresh context: order/specimen from a prior
            # patient must not bleed into this one.
            order = {}
            specimen = {}
            pid3 = _field(fields, 2)
            patient_name = _field(fields, 4)  # PID-5: family^given^middle^suffix^prefix
            patient = {
                "patient_identifier": _component(pid3, 0, comp_sep),
                "patient_assigning_authority": _component(pid3, 3, comp_sep) or None,
                "patient_family_name": _component(patient_name, 0, comp_sep) or None,
                "patient_given_name": _component(patient_name, 1, comp_sep) or None,
                "patient_birth_date": parse_date(_field(fields, 6)),
                "patient_sex": _field(fields, 7) or None,
            }
        elif seg_id == "OBR":
            # A new order resets the specimen context (an SPM belongs to one order).
            specimen = {}
            service = _field(fields, 3)
            order = {
                "placer_order_id": _field(fields, 1) or None,
                "filler_order_id": _field(fields, 2) or None,
                "specimen_identifier": _field(fields, 17) or None,  # OBR-18 (legacy carrier)
                "observed_at": parse_ts(_field(fields, 6)),  # OBR-7
                "test_code": _component(service, 0, comp_sep),
                "test_display": _component(service, 1, comp_sep) or None,
                "test_code_system": _map_system(_component(service, 2, comp_sep)),
            }
        elif seg_id == "SPM":
            # SPM-2 Specimen ID is the standards-correct carrier; OBR-18 is a legacy fallback.
            specimen = {
                "specimen_identifier": _component(_field(fields, 1), 0, comp_sep) or None,
            }
        elif seg_id == "OBX":
            set_id = _field(fields, 0) or str(len(results) + 1)
            value_type = _field(fields, 1)
            identifier = _field(fields, 2)
            raw_value = _field(fields, 4)

            value_numeric = None
            value_text = None
            if raw_value != "":
                if value_type in NUMERIC_TYPES:
                    value_numeric = _to_decimal(raw_value)
                    if value_numeric is None:
                        value_text = raw_value  # malformed numeric: keep as text
                else:
                    value_text = raw_value

            results.append(
                StagedResultInput(
                    source_locator=f"OBX-{set_id}",
                    patient_identifier=str(patient.get("patient_identifier", "")),
                    patient_assigning_authority=patient.get("patient_assigning_authority"),
                    patient_family_name=patient.get("patient_family_name"),
                    patient_given_name=patient.get("patient_given_name"),
                    patient_birth_date=patient.get("patient_birth_date"),
                    patient_sex=patient.get("patient_sex"),
                    placer_order_id=order.get("placer_order_id"),
                    filler_order_id=order.get("filler_order_id"),
                    specimen_identifier=specimen.get("specimen_identifier")
                    or order.get("specimen_identifier"),
                    test_code=_component(identifier, 0, comp_sep)
                    or str(order.get("test_code", "")),
                    test_code_system=_map_system(_component(identifier, 2, comp_sep))
                    if _component(identifier, 2, comp_sep)
                    else str(order.get("test_code_system", "")),
                    test_display=_component(identifier, 1, comp_sep) or order.get("test_display"),
                    value_numeric=value_numeric,
                    value_text=value_text,
                    value_type=value_type or None,
                    unit_code=_field(fields, 5) or None,
                    reference_range_text=_field(fields, 6) or None,
                    abnormal_flag=_field(fields, 7) or None,
                    result_status=_map_status(_field(fields, 10), f"OBX-{set_id}"),
                    observed_at=order.get("observed_at"),
                    issued_at=parse_ts(_field(fields, 14)),  # OBX-15 issue date
                )
            )

    return results
