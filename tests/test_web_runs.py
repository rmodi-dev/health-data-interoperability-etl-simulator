"""Run-history page renders whether or not the Dagster webserver is up."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="runs@example.org", password="pw-r")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as c:
        c.cookies.set("hios_session", raw)
        yield c


def test_runs_page_renders(client: TestClient) -> None:
    r = client.get("/console/runs")
    assert r.status_code == 200
    assert "not available" in r.text or "<table>" in r.text
