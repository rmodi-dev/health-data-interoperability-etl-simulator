"""Integration tests: row-count snapshot and the empty-database restore guard."""

import pytest
from sqlalchemy import Engine

from hios.db.repository import land_message
from hios.db.session import build_session_factory, session_scope
from hios.ops import COUNTED, SCHEMAS, app_tables, main, table_counts

pytestmark = pytest.mark.integration


def test_counts_cover_every_application_table(pg_engine: Engine) -> None:
    with session_scope(build_session_factory(pg_engine)) as session:
        counts = table_counts(session)
    assert set(counts) == {label for label, _model in COUNTED}
    assert all(isinstance(value, int) for value in counts.values())
    assert all(value == 0 for value in counts.values())


def test_counts_reflect_inserted_rows(pg_engine: Engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        land_message(
            session,
            channel="hl7_mllp",
            source_system="SYNTH_LIS",
            external_control_id="OPS-COUNT-1",
            payload="MSH|^~\\&|SYNTH_LIS|LAB|SYNTH_EMR|CLINIC|20260101||ORU^R01|OPS-COUNT-1|P|2.5.1\r",
        )
    with session_scope(factory) as session:
        counts = table_counts(session)
    assert counts["raw.ingest_message"] == 1
    assert counts["stg.lab_result"] == 0


def test_app_tables_lists_migrated_tables(pg_engine: Engine) -> None:
    tables = app_tables(pg_engine)
    assert "raw.ingest_message" in tables
    assert "fhir.resource" in tables
    assert all(name.split(".")[0] in SCHEMAS for name in tables)


def test_assert_empty_refuses_a_migrated_database(pg_engine: Engine, monkeypatch) -> None:
    # Point the CLI at the test database; the real hios database is never touched.
    monkeypatch.setenv("POSTGRES_DB", "hios_test")
    assert main(["assert-empty"]) == 1
