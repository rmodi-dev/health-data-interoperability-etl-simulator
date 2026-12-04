"""Normalize text files so the auto-fix hooks have nothing to do.

Ensures every tracked / untracked (non-ignored) text file ends with exactly one
newline and carries no trailing whitespace, preserving the file's dominant EOL.
Run before staging (`make tidy`) so the pre-commit gate is green on the first
pass instead of relying on end-of-file-fixer / trailing-whitespace to fix and
report Failed.
"""

from __future__ import annotations

import subprocess
from pathlib import Path


def _files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        capture_output=True,
        check=True,
    ).stdout
    return [Path(p.decode()) for p in out.split(b"\0") if p]


def _is_text(data: bytes) -> bool:
    return b"\0" not in data


def tidy(path: Path) -> bool:
    data = path.read_bytes()
    if not _is_text(data):
        return False
    eol = b"\r\n" if b"\r\n" in data else b"\n"
    text = data.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    lines = [ln.rstrip(b" \t") for ln in text.split(b"\n")]
    while lines and lines[-1] == b"":
        lines.pop()
    new = eol.join(lines) + eol if lines else b""
    if new != data:
        path.write_bytes(new)
        return True
    return False


def main() -> None:
    changed = [p for p in _files() if tidy(p)]
    for p in changed:
        print(f"tidied {p}")
    print(f"{len(changed)} file(s) normalized")


if __name__ == "__main__":
    main()
