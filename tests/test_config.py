"""Unit tests for the Settings foundation (no database required)."""

from pathlib import Path

import pytest
from sqlalchemy.engine import URL

from hios.config import Settings


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Isolate tests from the process environment and any local .env file."""
    for key in (
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.chdir(tmp_path)


def test_database_url_defaults() -> None:
    url = Settings().database_url
    assert isinstance(url, URL)
    assert url.drivername == "postgresql+psycopg"
    assert url.host == "127.0.0.1"
    assert url.port == 5432
    assert url.database == "hios"
    assert url.username == "hios"


def test_database_url_escapes_password(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_PASSWORD", "p@ss:word/?")
    url = Settings().database_url
    assert url.password == "p@ss:word/?"
    assert "p@ss:word/?" not in url.render_as_string(hide_password=False)


def test_settings_read_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("POSTGRES_HOST", "db.internal")
    monkeypatch.setenv("POSTGRES_PORT", "6543")
    settings = Settings()
    assert settings.postgres_host == "db.internal"
    assert settings.postgres_port == 6543
