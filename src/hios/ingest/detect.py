"""Identify an uploaded instrument file's wire protocol from its first record.

HL7 v2 ER7 must begin with the MSH segment; ASTM E1394 must begin with the H
record. The prefixes are disjoint, so detection is deterministic rather than a
guess: there is no ambiguous file to misroute. Asking the operator to declare the
protocol only adds a way to be wrong.

When neither prefix is present the error names what was actually seen and the
ordering rule it breaks, because "unrecognised format" alone is useless at a
bench. A leading UTF-8 BOM is tolerated. UTF-16 is not decoded here.

Synthetic data only.
"""

from __future__ import annotations

HL7 = "hl7"
ASTM = "astm"

# Records this project's ASTM subset knows about, other than the H header.
_ASTM_RECORDS = frozenset({"P", "O", "R", "C", "L"})
# HL7 segments this project parses, other than the MSH header.
_HL7_SEGMENTS = frozenset({"PID", "OBR", "SPM", "OBX", "MSA"})


def _first_record(text: str) -> str:
    """First non-blank record, with a leading BOM and any line ending normalised."""
    body = text.lstrip("\ufeff")
    for line in body.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if line.strip():
            return line
    return ""


def detect_protocol(text: str) -> str:
    """Return "hl7" or "astm", or raise ValueError with an operator-readable reason."""
    first = _first_record(text)
    if first.startswith("MSH|"):
        return HL7
    if first.startswith("H|"):
        return ASTM
    head = first.split("|", 1)[0]
    if head in _ASTM_RECORDS:
        raise ValueError(
            f"file: begins with an ASTM {head} record, but an ASTM E1394 message must "
            f"begin with H. Check the record order. First record: {first[:40]!r}."
        )
    if head in _HL7_SEGMENTS:
        raise ValueError(
            f"file: begins with an HL7 {head} segment, but an HL7 v2 message must "
            f"begin with MSH. Check the segment order. First segment: {first[:40]!r}."
        )
    raise ValueError(
        "file: unrecognised instrument format. Expected HL7 v2 (first segment MSH|) "
        f"or ASTM E1394 (first record H|). First record: {first[:40]!r}."
    )
