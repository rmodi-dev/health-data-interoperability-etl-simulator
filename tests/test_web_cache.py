"""Unit tests: cached-view protection and anonymous htmx fragment handling.

No database: with no session cookie the middleware never opens a connection.
"""

import pytest
from fastapi.testclient import TestClient

from hios.web.app import create_app

FRAGMENT_PATHS = [
    "/console/summary",
    "/console/health/status",
    "/console/runs/11111111-2222-3333-4444-555555555555/status",
]


def test_login_response_is_no_store() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/login")
    assert r.status_code == 200
    assert r.headers["cache-control"] == "no-store"


def test_static_assets_stay_cacheable() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/static/app.css")
    assert r.status_code == 200
    assert "no-store" not in r.headers.get("cache-control", "")


def test_pages_reload_when_restored_from_bfcache() -> None:
    with TestClient(create_app()) as client:
        text = client.get("/login").text
    assert "pageshow" in text
    assert "persisted" in text


@pytest.mark.parametrize("path", FRAGMENT_PATHS)
def test_anonymous_fragment_gets_hx_redirect(path: str) -> None:
    with TestClient(create_app()) as client:
        r = client.get(path, headers={"HX-Request": "true"}, follow_redirects=False)
    assert r.status_code == 401
    assert r.headers["hx-redirect"] == "/login"
    assert "<html" not in r.text.lower()
