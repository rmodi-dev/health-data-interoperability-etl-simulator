"""Unit tests for build-artifact rules (no build, no network)."""

import os
import zipfile
from pathlib import Path

from hios.dist_check import REQUIRED_MEMBERS, latest_wheel, main, missing_members

REPO_ROOT = Path(__file__).resolve().parents[1]


def _wheel(path: Path, names: list[str]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name in names:
            archive.writestr(name, "x")
    return path


def test_required_members_exist_in_the_source_tree() -> None:
    for name in REQUIRED_MEMBERS:
        assert (REPO_ROOT / "src" / name).is_file(), name


def test_every_replay_fixture_is_a_required_wheel_member() -> None:
    """The list is hardcoded to keep dist_check pure; this guards it against drift."""
    from hios.replay import CASES

    for case in CASES:
        assert f"hios/replay/fixtures/{case.fixture}" in REQUIRED_MEMBERS, case.fixture


def test_complete_wheel_reports_nothing_missing() -> None:
    assert missing_members(list(REQUIRED_MEMBERS)) == []


def test_missing_members_names_the_absent_assets() -> None:
    names = [n for n in REQUIRED_MEMBERS if "/static/" not in n]
    assert missing_members(names) == [n for n in REQUIRED_MEMBERS if "/static/" in n]


def test_latest_wheel_picks_the_most_recent(tmp_path: Path) -> None:
    older = _wheel(tmp_path / "hios-0.1.0-py3-none-any.whl", ["hios/__init__.py"])
    newer = _wheel(tmp_path / "hios-0.2.0-py3-none-any.whl", ["hios/__init__.py"])
    os.utime(older, (1_000_000, 1_000_000))
    os.utime(newer, (2_000_000, 2_000_000))
    assert latest_wheel(tmp_path) == newer


def test_latest_wheel_is_none_when_directory_has_no_wheel(tmp_path: Path) -> None:
    assert latest_wheel(tmp_path) is None


def test_cli_passes_on_a_complete_wheel(tmp_path: Path) -> None:
    _wheel(tmp_path / "hios-0.1.0-py3-none-any.whl", list(REQUIRED_MEMBERS))
    assert main([str(tmp_path)]) == 0


def test_cli_fails_when_assets_are_absent(tmp_path: Path) -> None:
    names = [n for n in REQUIRED_MEMBERS if "/static/" not in n]
    _wheel(tmp_path / "hios-0.1.0-py3-none-any.whl", names)
    assert main([str(tmp_path)]) == 1


def test_cli_fails_when_no_wheel_exists(tmp_path: Path) -> None:
    assert main([str(tmp_path)]) == 1


def test_cli_rejects_extra_arguments(tmp_path: Path) -> None:
    assert main([str(tmp_path), "extra"]) == 2
