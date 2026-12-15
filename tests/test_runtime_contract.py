"""Unit tests: the runtime contract stays consistent across declarations.

The Dockerfile base image, requires-python, the lockfile constraint, ruff's
target and pyright's version all name a Python minor. When they disagree the
image no longer describes the runtime it runs, and CI — which installs Python
from requires-python — cannot see it. These checks make the invariant
machine-checked rather than remembered.
"""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _pyproject() -> dict:
    return tomllib.loads((REPO_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


def _declared_minor() -> int:
    req = _pyproject()["project"]["requires-python"]
    match = re.search(r">=3\.(\d+)", req)
    assert match, req
    return int(match.group(1))


def test_dockerfile_base_image_matches_requires_python() -> None:
    dockerfile = (REPO_ROOT / "Dockerfile").read_text(encoding="utf-8")
    match = re.search(r"^FROM python:3\.(\d+)-", dockerfile, re.MULTILINE)
    assert match, dockerfile.splitlines()[0]
    minor = _declared_minor()
    assert int(match.group(1)) == minor
    assert f"<3.{minor + 1}" in _pyproject()["project"]["requires-python"]


def test_tooling_targets_match_the_declared_python() -> None:
    cfg = _pyproject()
    minor = _declared_minor()
    assert cfg["tool"]["ruff"]["target-version"] == f"py3{minor}"
    assert cfg["tool"]["pyright"]["pythonVersion"] == f"3.{minor}"


def test_lockfile_python_constraint_matches_pyproject() -> None:
    lock = (REPO_ROOT / "uv.lock").read_text(encoding="utf-8")
    assert f'requires-python = "==3.{_declared_minor()}.*"' in lock
