"""Repo hygiene invariants: local-only paths are ignored, placeholders stay empty."""

from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_gitignore_covers_local_only_paths() -> None:
    lines = (REPO_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    for entry in (".env", "infra/seed/*", "infra/logs/", "backups/", "docs/portfolio.md"):
        assert entry in lines


def test_env_example_secret_placeholders_are_empty() -> None:
    lines = (REPO_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    for key in ("POSTGRES_PASSWORD", "SECRET_KEY"):
        assert f"{key}=" in lines
