"""Golden replay: a committed synthetic corpus with declarative expectations.

Each case names a fixture, the defect it carries, and the DQA rules and disposition
it must produce. The runner (hios.replay.__main__) replays them through the real
ingest path and compares observed against expected; this module only declares the
corpus so the expectations are reviewable in one place.

All data is synthetic. Every control id is prefixed GOLDEN- so replay traffic is
identifiable in raw.ingest_message and never mistaken for a real feed.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"


@dataclass(frozen=True)
class ReplayCase:
    """One golden case: fixture, declared defect, and expected outcome."""

    name: str
    protocol: str  # "hl7" | "astm"
    fixture: str
    defect: str  # none | bad_checksum | inverted_timestamp | unmapped_code | duplicate
    expect_rules: tuple[str, ...]
    expect_disposition: str  # passed | quarantined | rejected


CASES: tuple[ReplayCase, ...] = (
    ReplayCase("hl7_valid", "hl7", "hl7_valid.hl7", "none", (), "passed"),
    ReplayCase("astm_valid", "astm", "astm_valid.astm", "none", (), "passed"),
    ReplayCase("astm_bad_checksum", "astm", "astm_valid.astm", "bad_checksum", (), "rejected"),
    ReplayCase(
        "hl7_inverted_timestamp",
        "hl7",
        "hl7_inverted.hl7",
        "inverted_timestamp",
        ("DQ-07",),
        "quarantined",
    ),
    ReplayCase(
        "hl7_unmapped_code", "hl7", "hl7_unmapped.hl7", "unmapped_code", ("DQ-05",), "quarantined"
    ),
    ReplayCase("hl7_duplicate", "hl7", "hl7_valid.hl7", "duplicate", (), "passed"),
)


def load_fixture(name: str) -> str:
    """Read a committed fixture and normalise its line endings to CR.

    Fixtures are stored as ordinary LF text so they stay readable and diffable;
    both wire protocols are CR-delimited, so the loader normalises here rather
    than committing control bytes.
    """
    text = (FIXTURES / name).read_text(encoding="utf-8")
    return text.replace("\r\n", "\r").replace("\n", "\r")
