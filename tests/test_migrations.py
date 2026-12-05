"""Integration tests: migrations are the schema source of truth."""

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, inspect, text

from hios.db.base import SCHEMAS

pytestmark = pytest.mark.integration


def test_head_is_current(pg_engine: Engine) -> None:
    with pg_engine.connect() as conn:
        current = conn.execute(text("select version_num from public.alembic_version")).scalar_one()
    assert current == "0002"


def test_models_and_migrated_database_agree(alembic_config: Config) -> None:
    command.check(alembic_config)


def test_downgrade_and_upgrade_roundtrip(pg_engine: Engine, alembic_config: Config) -> None:
    command.downgrade(alembic_config, "base")
    assert not set(SCHEMAS) & set(inspect(pg_engine).get_schema_names())
    command.upgrade(alembic_config, "head")
    assert set(SCHEMAS) <= set(inspect(pg_engine).get_schema_names())
