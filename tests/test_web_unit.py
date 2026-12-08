"""Unit tests for the web foundation (no database, no network)."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from starlette.requests import Request
from starlette.routing import Route

from hios.web.app import create_app
from hios.web.csrf import new_csrf_token, validate_csrf
from hios.web.routes_auth import router as auth_router
from hios.web.runs import parse_runs


def _request_with_cookie(value: str) -> Request:
    return Request({"type": "http", "headers": [(b"cookie", f"hios_csrf={value}".encode())]})


def test_healthz_needs_no_database() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/healthz").json() == {"status": "ok"}


def test_auth_router_carries_its_routes() -> None:
    paths = {route.path for route in auth_router.routes if isinstance(route, Route)}
    assert {"/login", "/register", "/logout"} <= paths


def test_expected_routes_respond() -> None:
    with TestClient(create_app()) as client:
        assert client.get("/login").status_code == 200
        assert client.get("/register").status_code == 200
        assert client.get("/logout").status_code == 405  # POST-only
        assert client.get("/whoami").status_code == 401
        assert client.get("/admin/ping").status_code == 401


def test_create_app_needs_no_database_credentials() -> None:
    app = create_app()
    assert app.state.session_factory is None  # built on first DB use, not at construction


def test_login_shows_configured_provider_buttons() -> None:
    app = create_app(oauth=SimpleNamespace(google=object()))
    with TestClient(app) as client:
        assert "Sign in with Google" in client.get("/login").text


def test_login_hides_buttons_when_unconfigured() -> None:
    # Explicit empty registry: the assertion must not depend on ambient .env credentials.
    with TestClient(create_app(oauth=SimpleNamespace())) as client:
        assert "Sign in with" not in client.get("/login").text


def test_parse_runs_payload() -> None:
    payload = {
        "data": {
            "runsOrError": {
                "__typename": "Runs",
                "results": [
                    {
                        "runId": "abc12345-0000-0000-0000-000000000000",
                        "status": "SUCCESS",
                        "pipelineName": "refresh_pipeline",
                        "startTime": 1700000000.0,
                        "endTime": 1700000001.0,
                    }
                ],
            }
        }
    }
    out = parse_runs(payload)
    assert out["available"] is True
    assert out["runs"][0]["status"] == "SUCCESS"
    assert out["runs"][0]["start"] is not None


def test_csrf_tokens_unique() -> None:
    assert new_csrf_token() != new_csrf_token()


def test_csrf_validate_matches_cookie_only() -> None:
    token = new_csrf_token()
    request = _request_with_cookie(token)
    assert validate_csrf(request, token) is True
    assert validate_csrf(request, "wrong") is False
    assert validate_csrf(request, None) is False
