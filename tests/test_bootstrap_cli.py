"""Unit tests for the auth CLI argument handling (no prompts, no database)."""

from hios.auth.__main__ import main


def test_no_command_prints_usage() -> None:
    assert main([]) == 2


def test_unknown_command_prints_usage() -> None:
    assert main(["not-a-command"]) == 2
