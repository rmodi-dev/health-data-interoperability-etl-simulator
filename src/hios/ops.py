"""Ops helpers for the backup/restore drill: row counts and an empty-database guard.

`counts` prints a stable, sorted JSON snapshot of every application table so a
pre-backup and post-restore snapshot can be diffed byte-for-byte.

`assert-empty` exits non-zero when any application schema already holds tables.
A plain-SQL dump recreates schemas and tables, so restoring into a populated
database would collide; the drill restores into a fresh volume before migrations.

Synthetic data only. Dumps still contain password and session-token hashes, so
backups/ stays gitignored and dumps are never committed.
"""

from __future__ import annotations

import json
import sys

from sqlalchemy import Engine, func, inspect, select
from sqlalchemy.orm import Session

from hios.auth.models import AppSession, AppUser, AuditLog, OidcIdentity
from hios.db.models import (
    DqaFinding,
    FhirResource,
    IngestMessage,
    LabOrder,
    LabResult,
    Patient,
    Specimen,
    StagedLabResult,
)
from hios.db.session import build_engine, build_session_factory, session_scope

SCHEMAS = ("raw", "stg", "core", "dq", "fhir", "auth")

COUNTED: tuple[tuple[str, type], ...] = (
    ("raw.ingest_message", IngestMessage),
    ("stg.lab_result", StagedLabResult),
    ("core.patient", Patient),
    ("core.lab_order", LabOrder),
    ("core.specimen", Specimen),
    ("core.lab_result", LabResult),
    ("dq.finding", DqaFinding),
    ("fhir.resource", FhirResource),
    ("auth.app_user", AppUser),
    ("auth.app_session", AppSession),
    ("auth.oidc_identity", OidcIdentity),
    ("auth.audit_log", AuditLog),
)

USAGE = "usage: python -m hios.ops {counts|assert-empty}"


def table_counts(session: Session) -> dict[str, int]:
    """Row count per application table, keyed by schema-qualified name."""
    return {
        label: session.execute(select(func.count()).select_from(model)).scalar_one()
        for label, model in COUNTED
    }


def app_tables(engine: Engine) -> list[str]:
    """Schema-qualified names of existing application tables, sorted."""
    inspector = inspect(engine)
    names: list[str] = []
    for schema in SCHEMAS:
        names.extend(f"{schema}.{table}" for table in inspector.get_table_names(schema=schema))
    return sorted(names)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 1 or args[0] not in ("counts", "assert-empty"):
        print(USAGE)
        return 2
    engine = build_engine()
    if args[0] == "counts":
        with session_scope(build_session_factory(engine)) as session:
            counts = table_counts(session)
        print(json.dumps(counts, sort_keys=True, indent=2))
        return 0
    tables = app_tables(engine)
    if tables:
        print(
            f"database is not empty: {len(tables)} application table(s) exist. "
            "Restore into a fresh volume (make db-clean && make db-up) before migrating."
        )
        return 1
    print("database is empty: safe to restore")
    return 0


if __name__ == "__main__":
    sys.exit(main())
