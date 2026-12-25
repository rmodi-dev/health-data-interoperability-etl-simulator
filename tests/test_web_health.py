"""Acceptance tests: the health page and its polling fragment."""

import re
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web import health
from hios.web.app import create_app

pytestmark = pytest.mark.integration

OK_MLLP = {"name": "mllp", "ok": True, "detail": "accepting connections at 127.0.0.1:2575"}
OK_ASTM = {"name": "astm", "ok": True, "detail": "accepting connections at 127.0.0.1:2576"}
DOWN_ASTM = {"name": "astm", "ok": False, "detail": "connection refused"}
OK_PROM = {"name": "prometheus", "ok": True, "detail": "accepting connections at 127.0.0.1:9090"}
DOWN_PROM = {"name": "prometheus", "ok": False, "detail": "connection refused"}
OK_DAGSTER = {"name": "dagster", "ok": True, "detail": "GraphQL endpoint responding"}
DOWN_DAGSTER = {"name": "dagster", "ok": False, "detail": "connection refused"}
DOWN_MLLP = {"name": "mllp", "ok": False, "detail": "connection refused"}


@pytest.fixture
def client(pg_engine, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setattr(health, "check_mllp", lambda *a, **k: OK_MLLP)
    monkeypatch.setattr(health, "check_astm", lambda *a, **k: OK_ASTM)
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: OK_DAGSTER)
    monkeypatch.setattr(health, "check_prometheus", lambda *a, **k: OK_PROM)
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="health@example.org", password="pw-h", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


@pytest.fixture
def admin_client(client: TestClient, pg_engine) -> Iterator[TestClient]:
    """Same probes as `client`, but an admin session: Prometheus is admin-only."""
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(
            session, email="health-admin@example.org", password="pw-ha", role="admin"
        )
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


@pytest.fixture
def operator_client(client: TestClient, pg_engine) -> Iterator[TestClient]:
    """Same probes as `client`, but an operator session: Dagster is operator+."""
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(
            session, email="health-op@example.org", password="pw-ho", role="operator"
        )
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


def test_health_page_renders_checks(client: TestClient) -> None:
    r = client.get("/console/health")
    assert r.status_code == 200
    assert "System health" in r.text
    assert "badge-success" in r.text
    assert 'hx-trigger="every 10s"' in r.text


def test_health_status_fragment_renders(client: TestClient) -> None:
    r = client.get("/console/health/status")
    assert r.status_code == 200
    assert "checked" in r.text
    assert "hx-get" not in r.text


def test_health_page_is_not_cached(client: TestClient) -> None:
    r = client.get("/console/health")
    assert r.headers["cache-control"] == "no-store"


def test_health_degraded_when_dagster_down(operator_client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: DOWN_DAGSTER)
    r = operator_client.get("/console/health")
    assert r.status_code == 200
    assert "badge-failure" in r.text
    assert "connection refused" in r.text


def test_health_degraded_when_mllp_down(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(health, "check_mllp", lambda *a, **k: DOWN_MLLP)
    r = client.get("/console/health/status")
    assert r.status_code == 200
    assert "down" in r.text


def test_health_reports_the_astm_listener(client: TestClient, monkeypatch) -> None:
    assert "astm" in client.get("/console/health/status").text
    monkeypatch.setattr(health, "check_astm", lambda *a, **k: DOWN_ASTM)
    frag = client.get("/console/health/status")
    assert frag.status_code == 200
    assert "badge-failure" in frag.text
    assert "connection refused" in frag.text


def test_health_reports_prometheus(admin_client: TestClient, monkeypatch) -> None:
    assert "prometheus" in admin_client.get("/console/health/status").text
    monkeypatch.setattr(health, "check_prometheus", lambda *a, **k: DOWN_PROM)
    frag = admin_client.get("/console/health/status")
    assert frag.status_code == 200
    assert "badge-failure" in frag.text


def test_health_hides_operator_tool_rows_from_viewers(client: TestClient) -> None:
    frag = client.get("/console/health/status")
    assert frag.status_code == 200
    assert "prometheus" not in frag.text
    assert "dagster" not in frag.text
    assert "mllp" in frag.text
    assert "astm" in frag.text


def test_health_scopes_tool_rows_for_operators(operator_client: TestClient) -> None:
    frag = operator_client.get("/console/health/status")
    assert frag.status_code == 200
    assert "dagster" in frag.text
    assert "prometheus" not in frag.text


def test_reachable_tool_links_out_in_a_new_tab(admin_client: TestClient) -> None:
    frag = admin_client.get("/console/tools")
    assert frag.status_code == 200
    assert 'href="/dagster"' in frag.text
    assert 'target="_blank"' in frag.text
    assert "hx-get" not in frag.text


def test_unreachable_tool_offers_an_alert_instead_of_navigating(
    admin_client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: DOWN_DAGSTER)
    frag = admin_client.get("/console/tools")
    assert frag.status_code == 200
    dagster = re.search(r'<a href="/dagster"[^>]*>', frag.text)
    assert dagster is not None
    assert 'hx-get="/console/tools/dagster/alert"' in dagster.group(0)
    assert re.search(r"\starget\s*=", dagster.group(0)) is None
    prometheus = re.search(r'<a href="/prometheus"[^>]*>', frag.text)
    assert prometheus is not None
    assert 'target="_blank"' in prometheus.group(0)


def test_tool_alert_is_dismissible(admin_client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: DOWN_DAGSTER)
    alert = admin_client.get("/console/tools/dagster/alert")
    assert alert.status_code == 200
    assert 'class="error"' in alert.text
    assert 'hx-get="/console/tools/alert/clear"' in alert.text
    cleared = admin_client.get("/console/tools/alert/clear")
    assert cleared.status_code == 200
    assert cleared.text == ""


def test_tool_alert_clears_itself_once_the_tool_recovers(
    admin_client: TestClient, monkeypatch
) -> None:
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: DOWN_DAGSTER)
    assert 'class="error"' in admin_client.get("/console/tools/dagster/alert").text
    monkeypatch.setattr(health, "check_dagster", lambda *a, **k: OK_DAGSTER)
    recovered = admin_client.get("/console/tools/dagster/alert")
    assert recovered.status_code == 200
    assert recovered.text == ""


def test_viewer_gets_no_tool_links(client: TestClient) -> None:
    frag = client.get("/console/tools")
    assert frag.status_code == 200
    assert "dagster" not in frag.text
    assert "prometheus" not in frag.text
