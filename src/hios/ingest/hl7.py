"""HL7 v2 ER7 parser: ORU^R01 -> StagedResultInput records.

Hand-rolled tokenizer: pure string logic, no database, no sockets, no hl7apy.
This module owns HL7 *wire syntax* only: segment splitting, MSH encoding and
field/component access. The output contract and the vocabulary/value/time
normalisers live in hios.ingest.normalise, shared with the ASTM path so neither
protocol depends on the other's internals.

Synthetic data only.
"""

from __future__ import annotations

from typing import Any

from hios.ingest.normalise import (
    StagedResultInput,
    map_status,
    map_system,
    parse_date,
    parse_ts,
    to_decimal,
)

DEFAULT_FIELD_SEP = "|"
DEFAULT_COMP_SEP = "^"
DEFAULT_SUB_SEP = "&"

# OBX-2 value types that carry a numeric observation.
NUMERIC_TYPES = {"NM"}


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
                "test_code_system": map_system(_component(service, 2, comp_sep)),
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
                    value_numeric = to_decimal(raw_value)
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
                    test_code_system=map_system(_component(identifier, 2, comp_sep))
                    if _component(identifier, 2, comp_sep)
                    else str(order.get("test_code_system", "")),
                    test_display=_component(identifier, 1, comp_sep) or order.get("test_display"),
                    value_numeric=value_numeric,
                    value_text=value_text,
                    value_type=value_type or None,
                    unit_code=_field(fields, 5) or None,
                    reference_range_text=_field(fields, 6) or None,
                    abnormal_flag=_field(fields, 7) or None,
                    result_status=map_status(_field(fields, 10), f"OBX-{set_id}"),
                    observed_at=order.get("observed_at"),
                    issued_at=parse_ts(_field(fields, 14)),  # OBX-15 issue date
                )
            )

    return results
