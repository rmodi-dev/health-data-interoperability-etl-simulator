"""Static checks on the declarative models (no database required)."""

from hios.db import models  # noqa: F401  # registers tables on Base.metadata
from hios.db.base import SCHEMAS, Base

EXPECTED_TABLES = {
    "raw.ingest_message",
    "stg.lab_result",
    "core.patient",
    "core.lab_order",
    "core.specimen",
    "core.lab_result",
    "dq.finding",
    "fhir.resource",
    "auth.app_user",
    "auth.app_session",
    "auth.audit_log",
    "auth.oidc_identity",
}


def test_metadata_covers_the_medallion_schemas() -> None:
    tables = Base.metadata.tables
    assert set(tables) == EXPECTED_TABLES
    assert {t.schema for t in tables.values()} == set(SCHEMAS)


def test_primary_keys_follow_the_naming_convention() -> None:
    for name, table in Base.metadata.tables.items():
        assert table.primary_key.name == f"pk_{name.split('.')[-1]}", name
