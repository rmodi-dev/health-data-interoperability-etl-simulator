"""Split an uploaded ASTM E1394 file into per-message record payloads.

Pure string logic: no database, no sockets. Line endings are normalised to LF for
boundary matching (Python's re multiline ^ anchors to LF, not CR), then each
message is returned as CR-terminated records. Messages are delimited by H record
starts, so a file may hold one message or many. NUL and E1381 framing bytes are
rejected: PostgreSQL TEXT cannot store NUL, and STX/ETX/ENQ/ACK belong to the wire
envelope, not the payload.

Synthetic data only.
"""

from __future__ import annotations

import re

_H_START = re.compile(r"(?m)^H\|")

# Characters that must never reach the database or the ASTM wire envelope.
_FORBIDDEN = ("\x00", "\x02", "\x03", "\x05", "\x06", "\x15", "\x17")


def split_messages(text: str, *, max_messages: int = 500) -> list[str]:
    """Normalise line endings and split on H-record boundaries.

    Raises ValueError with an operator-readable message when the content is
    empty, carries no H record, contains forbidden bytes, or exceeds the
    per-upload message cap.
    """
    for ch in _FORBIDDEN:
        if ch in text:
            raise ValueError(f"file: contains forbidden control byte 0x{ord(ch):02X}.")
    normalised = text.replace("\r\n", "\n").replace("\r", "\n")
    starts = [m.start() for m in _H_START.finditer(normalised)]
    if not starts:
        raise ValueError("file: no H record found; expected ASTM E1394 content.")
    if len(starts) > max_messages:
        raise ValueError(f"file: {len(starts)} messages exceeds the {max_messages}-message limit.")
    messages: list[str] = []
    for i, start in enumerate(starts):
        end = starts[i + 1] if i + 1 < len(starts) else len(normalised)
        chunk = normalised[start:end].strip("\n")
        if chunk:
            messages.append(chunk.replace("\n", "\r"))
    return messages
