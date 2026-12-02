"""Package foundation smoke tests."""

import re

import hios


def test_version_is_semver() -> None:
    assert re.fullmatch(r"\d+\.\d+\.\d+", hios.__version__)
