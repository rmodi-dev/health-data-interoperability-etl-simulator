"""MLLP (Minimal Lower Layer Protocol) framing codec for HL7 v2.

MLLP wraps each HL7 message in a three-byte envelope:
  SB (0x0B) + payload + EB (0x1C) + CR (0x0D)

HL7 v2 messages use CR (0x0D) as segment terminators, so CR is allowed
inside payloads. Only SB and EB are forbidden.

Reference: HL7 v2.5.1, Chapter 2.7 "Minimal Lower Layer Protocol".
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass

# MLLP framing bytes (ASCII control characters)
SB = b"\x0b"  # Start Block
EB = b"\x1c"  # End Block
CR = b"\x0d"  # Carriage Return (also HL7 segment terminator)

# ACK statuses (MSA-1)
ACK_AA = "AA"  # Application Accept
ACK_AE = "AE"  # Application Error
ACK_AR = "AR"  # Application Reject


class MllpFramingError(ValueError):
    """Malformed MLLP envelope."""


@dataclass(frozen=True)
class MshFields:
    """Parsed MSH segment fields (subset needed for ACK construction)."""

    field_sep: str
    encoding_chars: str
    sending_app: str
    sending_facility: str
    receiving_app: str
    receiving_facility: str
    datetime: str
    security: str
    message_type: str
    control_id: str
    processing_id: str
    version: str


def wrap_frame(payload: bytes) -> bytes:
    """Wrap an HL7 message in MLLP framing: SB + payload + EB + CR.

    Raises MllpFramingError if the payload contains SB or EB.
    """
    if SB in payload or EB in payload:
        raise MllpFramingError("payload contains MLLP framing bytes (SB=0x0B or EB=0x1C)")
    return SB + payload + EB + CR


def unwrap_frame(frame: bytes) -> bytes:
    """Strip MLLP framing from a complete frame.

    Raises MllpFramingError if the frame doesn't start with SB or end with EB+CR.
    """
    if not frame.startswith(SB):
        raise MllpFramingError(f"frame does not start with SB (0x0B): {frame[:10]!r}")
    if not frame.endswith(EB + CR):
        raise MllpFramingError(f"frame does not end with EB+CR (0x1C 0x0D): {frame[-10:]!r}")
    return frame[1:-2]


def split_frames(buffer: bytes) -> Iterator[bytes]:
    """Yield complete HL7 payloads from an MLLP byte stream.

    Partial trailing frames are left unconsumed: callers accumulate more bytes
    and re-run. A frame missing its CR after EB is not yielded.
    """
    while SB in buffer:
        start = buffer.index(SB)
        remainder = buffer[start + 1 :]
        if EB not in remainder:
            break  # incomplete frame
        end = remainder.index(EB)
        payload = remainder[:end]
        if end + 1 < len(remainder) and remainder[end + 1 : end + 2] == CR:
            yield payload
            buffer = remainder[end + 2 :]
        else:
            break  # missing CR after EB


def parse_msh_fields(payload: bytes) -> MshFields:
    """Extract MSH-3..MSH-12 from an HL7 message.

    Raises MllpFramingError if the payload doesn't start with "MSH" or carries
    fewer than 10 fields after the encoding characters.
    """
    text = payload.decode("ascii", errors="replace")
    if not text.startswith("MSH"):
        raise MllpFramingError(f"payload does not start with 'MSH': {text[:20]!r}")

    msh_segment = text.split("\r", 1)[0]
    field_sep = msh_segment[3]
    encoding_chars = msh_segment[4:8] if len(msh_segment) >= 8 else ""

    fields = msh_segment[9:].split(field_sep)
    if len(fields) < 10:
        raise MllpFramingError(f"MSH segment has {len(fields)} fields, expected >= 10")

    return MshFields(
        field_sep=field_sep,
        encoding_chars=encoding_chars,
        sending_app=fields[0],
        sending_facility=fields[1],
        receiving_app=fields[2],
        receiving_facility=fields[3],
        datetime=fields[4],
        security=fields[5],
        message_type=fields[6],
        control_id=fields[7],
        processing_id=fields[8],
        version=fields[9],
    )


def build_ack(
    inbound_msh: MshFields,
    status: str,
    sending_app: str = "SYNTH_EMR",
    sending_facility: str = "CLINIC",
) -> bytes:
    """Construct a framed ACK (MSH + MSA) echoing the inbound control id."""
    if status not in (ACK_AA, ACK_AE, ACK_AR):
        raise ValueError(f"invalid ACK status: {status!r}")

    sep = inbound_msh.field_sep
    now = inbound_msh.datetime  # reuse inbound timestamp for simplicity

    msh = (
        f"MSH{sep}{inbound_msh.encoding_chars}{sep}"
        f"{sending_app}{sep}{sending_facility}{sep}"
        f"{inbound_msh.sending_app}{sep}{inbound_msh.sending_facility}{sep}"
        f"{now}{sep}{sep}"
        f"{inbound_msh.message_type.split('^')[0]}^ACK{sep}"
        f"{inbound_msh.control_id}{sep}P{sep}{inbound_msh.version}"
    )
    msa = f"MSA{sep}{status}{sep}{inbound_msh.control_id}"

    payload = f"{msh}\r{msa}\r".encode("ascii")
    return wrap_frame(payload)
