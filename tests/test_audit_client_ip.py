"""Acceptance tests: audit rows carry the account and the client address."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hios.auth.models import AuditLog
from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="auditip@example.org", password="pw-a", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


def _rows(pg_engine, action: str) -> list[AuditLog]:
    with session_scope(build_session_factory(pg_engine)) as session:
        return list(
            session.execute(select(AuditLog).where(AuditLog.action == action)).scalars().all()
        )


def test_login_audit_records_client_ip(client: TestClient, pg_engine) -> None:
    client.get("/login")
    r = client.post(
        "/login",
        data={
            "email": "auditip@example.org",
            "password": "pw-a",
            "csrf_token": client.cookies["hios_csrf"],
        },
        follow_redirects=False,
    )
    assert r.status_code == 303
    rows = _rows(pg_engine, "login")
    assert rows
    assert all(row.client_ip == "testclient" for row in rows)


def test_fhir_metadata_is_audited(client: TestClient, pg_engine) -> None:
    assert client.get("/fhir/metadata").status_code == 200
    rows = _rows(pg_engine, "fhir_metadata")
    assert len(rows) == 1
    assert rows[0].client_ip == "testclient"


def test_anonymous_metadata_is_not_audited(client: TestClient, pg_engine) -> None:
    client.cookies.delete("hios_session")
    assert client.get("/fhir/metadata").status_code == 401
    assert _rows(pg_engine, "fhir_metadata") == []
