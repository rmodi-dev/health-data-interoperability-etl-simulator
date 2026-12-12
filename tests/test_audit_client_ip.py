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


def _all_rows(pg_engine) -> list[AuditLog]:
    with session_scope(build_session_factory(pg_engine)) as session:
        return list(session.execute(select(AuditLog)).scalars().all())


def _rows(pg_engine, action: str) -> list[AuditLog]:
    return [row for row in _all_rows(pg_engine) if row.action == action]


def test_login_audit_records_client_ip(client: TestClient, pg_engine) -> None:
    # The fixture already wrote a login row outside any request; compare only the
    # rows this request adds, identified by id rather than by timestamp.
    before = {row.id for row in _all_rows(pg_engine)}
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
    added = [row for row in _all_rows(pg_engine) if row.id not in before]
    logins = [row for row in added if row.action == "login"]
    assert len(logins) == 1
    assert logins[0].client_ip == "testclient"


def test_non_request_writes_have_no_client_ip(client: TestClient, pg_engine) -> None:
    # register_user/create_session ran in the fixture, outside a request context.
    rows = _rows(pg_engine, "register")
    assert rows
    assert all(row.client_ip is None for row in rows)


def test_fhir_metadata_is_audited(client: TestClient, pg_engine) -> None:
    assert client.get("/fhir/metadata").status_code == 200
    rows = _rows(pg_engine, "fhir_metadata")
    assert len(rows) == 1
    assert rows[0].client_ip == "testclient"


def test_anonymous_metadata_is_not_audited(client: TestClient, pg_engine) -> None:
    client.cookies.delete("hios_session")
    assert client.get("/fhir/metadata").status_code == 401
    assert _rows(pg_engine, "fhir_metadata") == []
