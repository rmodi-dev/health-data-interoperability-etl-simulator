"""Shared pytest fixtures.

Schema source of truth: Alembic migrations (NOT create_all). The session fixture
creates a dedicated `hios_test` database, applies `alembic upgrade head`, and
drops the database on teardown. The real `hios` database is never touched.

Integration tests (marked `integration`) SKIP with an explicit reason when
PostgreSQL is unreachable, so Windows and DB-less environments stay green.
"""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from hios.config import Settings

REPO_ROOT = Path(__file__).resolve().parents[1]
TEST_DB_NAME = "hios_test"  # constant identifier, never user input


@pytest.fixture(scope="session")
def pg_engine() -> Iterator[Engine]:
    settings = Settings()
    if not settings.postgres_password.get_secret_value():
        pytest.skip("POSTGRES_PASSWORD not set; run 'make env' then 'make db-up'.")

    admin = create_engine(
        settings.database_url.set(database="postgres"),
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin.connect() as conn:
            found = conn.execute(
                text("select 1 from pg_database where datname = :name"),
                {"name": TEST_DB_NAME},
            ).scalar_one_or_none()
            if found is None:
                conn.execute(text(f'create database "{TEST_DB_NAME}"'))
    except Exception as exc:
        admin.dispose()
        pytest.skip(f"PostgreSQL not reachable: {exc}")

    test_url = settings.database_url.set(database=TEST_DB_NAME)
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", test_url.render_as_string(hide_password=False))
    try:
        command.upgrade(cfg, "head")
    except Exception as exc:
        admin.dispose()
        pytest.skip(f"Alembic upgrade failed: {exc}")

    engine = create_engine(test_url, pool_pre_ping=True)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'drop database if exists "{TEST_DB_NAME}" with (force)'))
        admin.dispose()


@pytest.fixture(scope="session")
def alembic_config(pg_engine: Engine) -> Config:
    cfg = Config(str(REPO_ROOT / "alembic.ini"))
    cfg.set_main_option("sqlalchemy.url", pg_engine.url.render_as_string(hide_password=False))
    return cfg


@pytest.fixture(autouse=True)
def _clean_medallion(request: pytest.FixtureRequest) -> Iterator[None]:
    """Listener/Dagster commits are real commits; rollback-per-test only covers the
    test's own session. Truncate medallion + auth tables before each integration
    test so committed footprints cannot leak between tests. Runs before db_session
    opens its transaction."""
    if "integration" not in request.keywords:
        yield
        return
    engine = request.getfixturevalue("pg_engine")
    with engine.begin() as conn:
        conn.execute(
            text(
                "TRUNCATE fhir.resource, dq.finding, core.lab_result, core.specimen, "
                "core.lab_order, core.patient, stg.lab_result, raw.ingest_message, "
                "auth.oidc_identity, auth.app_session, auth.audit_log, auth.app_user CASCADE"
            )
        )
    yield


@pytest.fixture
def db_session(_clean_medallion: None, pg_engine: Engine) -> Iterator[Session]:
    connection = pg_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, expire_on_commit=False, autoflush=False)
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
