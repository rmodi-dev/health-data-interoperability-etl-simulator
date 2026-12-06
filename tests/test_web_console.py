"""Integration tests: console pages require auth and render against real data."""

import uuid

import pytest
from fastapi.testclient import TestClient

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine):
    factory = build_session_factory(pg_engine)
    with TestClient(create_app(session_factory=factory)) as c:
        yield c


def _login(client: TestClient, pg_engine, email: str) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email=email, password="pw-console")
        _row, raw = create_session(session, user)
    client.cookies.set("hios_session", raw)


def test_console_redirects_when_anonymous(client: TestClient) -> None:
    r = client.get("/console/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_console_pages_render_when_signed_in(client: TestClient, pg_engine) -> None:
    _login(client, pg_engine, "console@example.org")
    assert client.get("/console/").status_code == 200
    assert client.get("/console/simulator").status_code == 200
    assert client.get("/console/findings").status_code == 200
    assert client.get("/console/fhir").status_code == 200


def test_console_lineage_unknown_message(client: TestClient, pg_engine) -> None:
    _login(client, pg_engine, "lineage@example.org")
    r = client.get(f"/console/lineage/{uuid.uuid4()}")
    assert r.status_code == 200
    assert b"Message Not Found" in r.content


def test_console_simulator_run_without_listener_is_502(client: TestClient, pg_engine) -> None:
    _login(client, pg_engine, "sim@example.org")
    r = client.post("/console/simulator/run")
    assert r.status_code == 502
