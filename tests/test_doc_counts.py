"""Unit test: the README and the evidence ledger cite the same suite size.

Both documents state the current test count. Nothing checked they agreed, so the
README drifted to 473 while the ledger said 495. This pins them together without
hardcoding a number that changes with every commit.

Each file also cites the historical v0.1.0 count, so the largest figure in each
is the current one.
"""

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _largest_cited_count(path: Path) -> int:
    text = path.read_text(encoding="utf-8")
    figures = [int(n) for n in re.findall(r"\*\*(\d+) tests\*\*", text)]
    assert figures, f"no suite count cited in {path.name}"
    return max(figures)


def test_readme_and_ledger_cite_the_same_suite_size() -> None:
    readme = _largest_cited_count(REPO_ROOT / "README.md")
    ledger = _largest_cited_count(REPO_ROOT / "docs" / "evidence-ledger.md")
    assert readme == ledger, f"README says {readme}, ledger says {ledger}"
