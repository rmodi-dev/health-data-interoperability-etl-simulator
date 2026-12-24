"""ASTM E1381 framing and a declared E1394 (CLSI LIS2-A2) record subset.

E1381 envelope:  STX <frame-number> <text> ETX <C1><C2> CR LF
The checksum is the modulo-256 sum of every byte from the frame number through
ETX (or ETB) inclusive, rendered as two uppercase hex characters.

E1394 records are CR-separated, fields '|', components '^'. This module maps a
DECLARED SUBSET onto the same StagedResultInput contract as the HL7 path, so both
protocols share one DQA gate and one FHIR projection:

    H  header      ignored (this subset fixes the delimiters)
    P  patient     P-3 lab id (P-2 fallback), P-5 family^given, P-7 birthdate, P-8 sex
    O  order       O-2 specimen id (also the order key), O-7 collection time
    R  result      R-2 universal test id, R-3 value, R-4 units, R-5 range,
                   R-6 abnormal flag, R-8 status, R-12 completion time
    C  comment     ignored
    L  terminator  ends the message

Boundaries, documented rather than hidden:
* This is an E1394-inspired subset, NOT a conformance claim.
* E1394 does not standardise a coding-system slot in the Universal Test ID. Our
  synthetic feed carries it in the sixth component (^^^code^display^system) as a
  declared local convention. An absent or unknown system stays absent/unknown so
  DQ-05 can detect it, exactly as on the HL7 path.
* ASTM declares no value type, so value_type stays None and DQ-08 (an OBX-2 rule)
  does not apply here. A non-numeric R-3 is kept as text, never dropped.

Synthetic data only.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

# Shared, protocol-neutral contract and normalisers: neither wire parser owns them.
from hios.ingest.normalise import (
    StagedResultInput,
    map_status,
    map_system,
    parse_date,
    parse_ts,
    to_decimal,
)

ENQ = b"\x05"  # Enquiry
ACK = b"\x06"  # Acknowledge
NAK = b"\x15"  # Negative acknowledge
EOT = b"\x04"  # End of transmission
STX = b"\x02"  # Start of text
ETX = b"\x03"  # End of text (final frame)
ETB = b"\x17"  # End of transmission block (intermediate frame)
CR = b"\x0d"
LF = b"\x0a"


class AstmFramingError(ValueError):
    """Malformed E1381 envelope or failed checksum."""


def checksum(body: bytes) -> str:
    """Modulo-256 sum of frame-number-through-ETX bytes, as two uppercase hex chars."""
    return f"{sum(body) % 256:02X}"


def wrap_frame(text: str, frame_number: int = 1) -> bytes:
    """Frame an E1394 message: STX + FN + text + ETX + checksum + CR + LF."""
    if not 0 <= frame_number <= 7:
        raise AstmFramingError(f"frame number must be 0..7, got {frame_number!r}")
    body = f"{frame_number}{text}".encode("ascii") + ETX
    return STX + body + checksum(body).encode("ascii") + CR + LF


def unwrap_frame(frame: bytes) -> str:
    """Verify one complete frame and return its text.

    Raises AstmFramingError on a missing STX, a missing CR+LF terminator, an
    absent ETX/ETB, or a checksum that does not match the computed value.
    """
    if not frame.startswith(STX):
        raise AstmFramingError(f"frame does not start with STX (0x02): {frame[:10]!r}")
    if not frame.endswith(CR + LF):
        raise AstmFramingError(f"frame does not end with CR+LF: {frame[-10:]!r}")
    inner = frame[1:-2]
    if len(inner) < 4:
        raise AstmFramingError("frame too short for a frame number, ETX and checksum")
    body, given = inner[:-2], inner[-2:]
    if body[-1:] not in (ETX, ETB):
        raise AstmFramingError("frame carries no ETX/ETB before its checksum")
    expected = checksum(body).encode("ascii")
    if given != expected:
        raise AstmFramingError(f"checksum mismatch: carried {given!r}, computed {expected!r}")
    return body[1:-1].decode("ascii", errors="replace")


def split_frames(buffer: bytes) -> Iterator[str]:
    """Yield the text of each complete frame; a partial trailing frame is left."""
    while STX in buffer:
        start = buffer.index(STX)
        remainder = buffer[start + 1 :]
        end = remainder.find(CR + LF)
        if end == -1:
            break
        yield unwrap_frame(STX + remainder[: end + 2])
        buffer = remainder[end + 2 :]


@dataclass(frozen=True)
class AstmHeader:
    """H-record identity under the declared subset: H-3 control id, H-4 sender."""

    control_id: str
    sender: str


def parse_header(text: str) -> AstmHeader:
    """Read the H record's message control id and sender.

    Raises AstmFramingError when there is no H record or no control id: the ingest
    natural key (channel, source_system, external_control_id) cannot be built
    without it.
    """
    for record in text.split("\r"):
        if record.startswith("H|"):
            fields = record.split("|")
            control_id = _field(fields, 3)
            if not control_id:
                raise AstmFramingError("H record carries no message control id (H-3)")
            return AstmHeader(control_id=control_id, sender=_field(fields, 4))
    raise AstmFramingError("message carries no H record")


def _field(fields: list[str], number: int) -> str:
    """ASTM field by 1-based number; fields[0] is the record letter, so index == number."""
    return fields[number] if number < len(fields) else ""


def _component(value: str, index: int) -> str:
    parts = value.split("^")
    return parts[index] if index < len(parts) else ""


def parse_lis2a2(text: str) -> list[StagedResultInput]:
    """Parse the declared E1394 subset into one StagedResultInput per R record."""
    patient: dict[str, Any] = {}
    order: dict[str, Any] = {}
    results: list[StagedResultInput] = []

    for record in text.split("\r"):
        if not record.strip():
            continue
        fields = record.split("|")
        kind = fields[0][:1]

        if kind == "P":
            name = _field(fields, 5)
            patient = {
                "patient_identifier": _field(fields, 3) or _field(fields, 2),
                "patient_family_name": _component(name, 0) or None,
                "patient_given_name": _component(name, 1) or None,
                "patient_birth_date": parse_date(_field(fields, 7)),
                "patient_sex": _field(fields, 8) or None,
            }
            order = {}
        elif kind == "O":
            specimen = _field(fields, 2)
            order = {
                "filler_order_id": specimen or None,
                "specimen_identifier": specimen or None,
                "observed_at": parse_ts(_field(fields, 7)),
            }
        elif kind == "R":
            set_id = _field(fields, 1) or str(len(results) + 1)
            test_id = _field(fields, 2)
            raw_value = _field(fields, 3)
            value_numeric = to_decimal(raw_value) if raw_value else None
            results.append(
                StagedResultInput(
                    source_locator=f"R-{set_id}",
                    patient_identifier=str(patient.get("patient_identifier", "")),
                    patient_family_name=patient.get("patient_family_name"),
                    patient_given_name=patient.get("patient_given_name"),
                    patient_birth_date=patient.get("patient_birth_date"),
                    patient_sex=patient.get("patient_sex"),
                    filler_order_id=order.get("filler_order_id"),
                    specimen_identifier=order.get("specimen_identifier"),
                    test_code=_component(test_id, 3),
                    test_code_system=map_system(_component(test_id, 5)),
                    test_display=_component(test_id, 4) or None,
                    value_numeric=value_numeric,
                    value_text=raw_value if raw_value and value_numeric is None else None,
                    unit_code=_field(fields, 4) or None,
                    reference_range_text=_field(fields, 5) or None,
                    abnormal_flag=_field(fields, 6) or None,
                    result_status=map_status(_field(fields, 8), f"R-{set_id}"),
                    observed_at=order.get("observed_at"),
                    issued_at=parse_ts(_field(fields, 12)),
                )
            )
        elif kind == "L":
            break

    return results
