"""Unit tests: every CI job is time-bounded.

Run #201 hung for fifty minutes before it was cancelled by hand. GitHub's
default job timeout is 360 minutes, so an unbounded job lets a single hanging
test consume six hours of runner time. The bound is the guard; this pins it.
"""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[1]


def _jobs() -> dict:
    workflow = yaml.safe_load(
        (REPO_ROOT / ".github" / "workflows" / "ci-cd.yml").read_text(encoding="utf-8")
    )
    return workflow["jobs"]


def test_every_ci_job_declares_a_timeout() -> None:
    for name, job in _jobs().items():
        assert "timeout-minutes" in job, name
        assert 1 <= job["timeout-minutes"] <= 30, name
