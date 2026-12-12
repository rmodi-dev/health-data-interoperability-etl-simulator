"""Acceptance tests: run detail page and the self-terminating status poller."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web import dagster, routes_console
from hios.web.app import create_app

pytestmark = pytest.mark.integration

RID = "11111111-2222-3333-4444-555555555555"


def _state(status: str, terminal: bool) -> dict:
    return {
        "available": True,
        "not_found": False,
        "error": None,
        "run": {
            "run_id": RID,
            "status": status,
            "job": "simulate_feed_job",
            "has_stats": True,
            "steps_succeeded": 1,
            "steps_failed": 0,
            "materializations": 0,
            "terminal": terminal,
        },
    }


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="rundetail@example.org", password="pw-r", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


def _patch(monkeypatch, state: dict) -> None:
    monkeypatch.setattr(dagster, "fetch_run", lambda run_id: state)
    monkeypatch.setattr(
        dagster,
        "fetch_logs",
        lambda run_id: {
            "available": True,
            "error": None,
            "logs": [
                {
                    "level": "INFO",
                    "message": "hello",
                    "timestamp": "1700000000000",
                    "step_key": "simulate_feed",
                }
            ],
            "truncated": False,
        },
    )


def test_run_detail_renders(client: TestClient, monkeypatch) -> None:
    _patch(monkeypatch, _state("STARTED", False))
    r = client.get(f"/console/runs/{RID}")
    assert r.status_code == 200
    assert "Run detail" in r.text


def test_run_detail_unknown_run_404(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        dagster,
        "fetch_run",
        lambda run_id: {"available": True, "not_found": True, "error": "nope", "run": None},
    )
    assert client.get(f"/console/runs/{RID}").status_code == 404


def test_run_detail_degraded_when_dagster_down(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        dagster,
        "fetch_run",
        lambda run_id: {
            "available": False,
            "not_found": False,
            "error": "unreachable",
            "run": None,
        },
    )
    r = client.get(f"/console/runs/{RID}")
    assert r.status_code == 200
    assert "unreachable" in r.text


def test_status_polls_while_running(client: TestClient, monkeypatch) -> None:
    _patch(monkeypatch, _state("STARTED", False))
    r = client.get(f"/console/runs/{RID}/status")
    assert r.status_code == 200
    assert 'hx-trigger="every 2s"' in r.text


def test_status_stops_when_terminal(client: TestClient, monkeypatch) -> None:
    _patch(monkeypatch, _state("SUCCESS", True))
    r = client.get(f"/console/runs/{RID}/status")
    assert r.status_code == 200
    assert 'hx-trigger="every 2s"' not in r.text


def test_run_history_links_to_detail(client: TestClient, monkeypatch) -> None:
    monkeypatch.setattr(
        routes_console,
        "fetch_runs",
        lambda: {
            "available": True,
            "error": None,
            "runs": [
                {
                    "run_id": RID,
                    "status": "SUCCESS",
                    "job": "simulate_feed_job",
                    "start": None,
                    "end": None,
                }
            ],
        },
    )
    r = client.get("/console/runs")
    assert r.status_code == 200
    assert f'href="/console/runs/{RID}"' in r.text
