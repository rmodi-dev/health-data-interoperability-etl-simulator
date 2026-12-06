"""Integration tests for the web console pages (dashboard, findings, FHIR browse, simulator)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    """Create a test client with a session factory."""
    factory = build_session_factory(pg_engine)
    with TestClient(create_app(session_factory=factory)) as c:
        yield c


def _login(client: TestClient, pg_engine, email: str) -> None:
    """Helper: register a user, create a session, and set the session cookie."""
    factory: sessionmaker[Session] = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email=email, password="pw-test")
        _row, raw = create_session(session, user)
    client.cookies.set("hios_session", raw)


def test_console_redirects_when_anonymous(client: TestClient) -> None:
    """Anonymous requests to /console/ redirect to /login."""
    r = client.get("/console/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_dashboard_renders_when_signed_in(client: TestClient, pg_engine) -> None:
    """Signed-in users see the dashboard with layer counts."""
    _login(client, pg_engine, "dash@example.org")
    r = client.get("/console/")
    assert r.status_code == 200
    assert b"Dashboard" in r.content
    assert b"Raw Layer" in r.content


def test_findings_page_renders(client: TestClient, pg_engine) -> None:
    """Signed-in users can view the findings page."""
    _login(client, pg_engine, "find@example.org")
    r = client.get("/console/findings")
    assert r.status_code == 200
    assert b"DQA Findings" in r.content


def test_fhir_browse_renders(client: TestClient, pg_engine) -> None:
    """Signed-in users can view the FHIR browse page."""
    _login(client, pg_engine, "fhir@example.org")
    r = client.get("/console/fhir")
    assert r.status_code == 200
    assert b"FHIR Resources" in r.content


def test_simulator_form_renders(client: TestClient, pg_engine) -> None:
    """Signed-in users can view the simulator form."""
    _login(client, pg_engine, "form@example.org")
    r = client.get("/console/simulator")
    assert r.status_code == 200
    assert b"Run Simulator" in r.content


def test_simulator_run_without_listener_is_502(client: TestClient, pg_engine, monkeypatch) -> None:
    """Simulator run should return 502 if the listener is unreachable."""
    _login(client, pg_engine, "sim@example.org")

    def mock_send_batch(*args, **kwargs):
        raise ConnectionRefusedError("Connection refused")

    monkeypatch.setattr("hios.web.routes_console.send_batch", mock_send_batch)

    r = client.post("/console/simulator/run")
    assert r.status_code == 502
