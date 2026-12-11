"""Split an uploaded HL7 file into per-message payloads for the MLLP path.

Pure string logic: no database, no sockets. Line endings are normalised to LF
for boundary matching (Python's re multiline ^ anchors to LF, not CR), then each
message is returned as CR-terminated ER7. Messages are delimited by MSH segment
starts, so a file may hold one message or many. NUL and MLLP framing bytes are
rejected: PostgreSQL TEXT cannot store NUL, and SB/EB belong to the wire
envelope, not the payload.

Synthetic data only.
"""

from __future__ import annotations

import re

_MSH_START = re.compile(r"(?m)^MSH")

# Characters that must never reach the database or the MLLP wire.
_FORBIDDEN = ("\x00", "\x0b", "\x1c")


def split_messages(text: str, *, max_messages: int = 500) -> list[str]:
    """Normalise line endings and split on MSH boundaries.

    Raises ValueError with an operator-readable message when the content is
    empty, carries no MSH segment, contains forbidden bytes, or exceeds the
    per-upload message cap.
    """
    for ch in _FORBIDDEN:
        if ch in text:
            raise ValueError(f"file: contains forbidden control byte 0x{ord(ch):02X}.")
    # Match on LF: re's multiline ^ does not recognise CR as a line boundary.
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    starts = [m.start() for m in _MSH_START.finditer(normalised)]
    if not starts:
        raise ValueError("file: no MSH segment found; expected HL7 v2 ER7 content.")
    if len(starts) > max_messages:
        raise ValueError(f"file: {len(starts)} messages exceeds the {max_messages}-message limit.")
    messages: list[str] = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(normalised)
        chunk = normalised[start:end].strip("\n")
        if chunk:
            messages.append(chunk.replace("\n", "\r"))
    return messages
