"""Makefile hygiene: DB targets exist, recipes start with a real TAB, targets are documented."""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]

DB_TARGETS = {
    "db-up",
    "db-down",
    "db-logs",
    "db-shell",
    "db-clean",
    "db-migrate",
    "db-migrate-check",
    "db-history",
    "db-backup",
    "db-restore",
    "db-counts",
}

_TARGET = re.compile(r"^([a-zA-Z][a-zA-Z0-9_-]*):")


def test_db_targets_use_tab_recipes() -> None:
    lines = (REPO_ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    found: set[str] = set()
    for i, line in enumerate(lines):
        name = line.split(":")[0] if ":" in line else ""
        if name in DB_TARGETS:
            found.add(name)
            assert i + 1 < len(lines), f"{name} has no recipe line"
            assert lines[i + 1].startswith("\t"), f"{name} recipe must start with a TAB"
    assert found == DB_TARGETS


def test_every_target_has_a_help_comment() -> None:
    lines = (REPO_ROOT / "Makefile").read_text(encoding="utf-8").splitlines()
    undocumented = [
        match.group(1) for line in lines if (match := _TARGET.match(line)) and "## " not in line
    ]
    assert undocumented == []
