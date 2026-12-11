"""Every console and admin page rejects anonymous callers before touching data.

These are unit tests: with no session cookie the middleware never opens a
database connection, so the guards are provable without PostgreSQL.
"""

import pytest
from fastapi.testclient import TestClient

from hios.web.app import create_app

CONSOLE_PATHS = [
    "/console",
    "/console/summary",
    "/console/runs",
    "/console/findings",
    "/console/results",
    "/console/fhir",
    "/console/results/00000000-0000-0000-0000-000000000000",
    "/console/fhir/Observation/abc",
    "/console/simulator",
    "/console/upload",
    "/console/messages",
    "/admin/users",
]


@pytest.mark.parametrize("path", CONSOLE_PATHS)
def test_anonymous_console_access_redirects_to_login(path: str) -> None:
    with TestClient(create_app()) as client:
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/login"


def test_signed_in_root_redirects_to_console(pg_engine) -> None:
    """Signed-in visitor to / lands on the dashboard, not a separate Home page."""
    from hios.auth.service import create_session, register_user
    from hios.db.session import build_session_factory, session_scope

    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email="rootredir@example.org", password="pw-r", role="viewer")
        _row, raw = create_session(session, user)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        r = client.get("/", follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/console"
