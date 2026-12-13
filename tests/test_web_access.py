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
    "/console/runs/11111111-2222-3333-4444-555555555555",
    "/console/findings",
    "/console/results",
    "/console/fhir",
    "/console/results/00000000-0000-0000-0000-000000000000",
    "/console/fhir/Observation/abc",
    "/console/simulator",
    "/console/upload",
    "/console/messages",
    "/console/health",
    "/console/health/status",
    "/admin/users",
]


@pytest.mark.parametrize("path", CONSOLE_PATHS)
def test_anonymous_console_access_redirects_to_login(path: str) -> None:
    with TestClient(create_app()) as client:
        r = client.get(path, follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/login"
