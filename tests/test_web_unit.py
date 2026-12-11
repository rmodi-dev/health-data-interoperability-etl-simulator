"""Unit tests for the web foundation (no database, no network)."""

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from starlette.requests import Request
from starlette.routing import Route

from hios.web.app import create_app
from hios.web.csrf import new_csrf_token, validate_csrf
from hios.web.routes_auth import router as auth_router
from hios.web.runs import parse_runs

_WEB_TEMPLATES = Path(__file__).parents[1] / "src" / "hios" / "web" / "templates"
_templates = Environment(loader=FileSystemLoader(str(_WEB_TEMPLATES)), autoescape=True)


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
    assert app.state.session_factory is None


def test_login_shows_configured_provider_buttons() -> None:
    app = create_app(oauth=SimpleNamespace(google=object()))
    with TestClient(app) as client:
        assert "Sign in with Google" in client.get("/login").text


def test_login_hides_buttons_when_unconfigured() -> None:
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


# --- Nav + header tests: pure template rendering, no database. ----------------


def _render_base(
    *,
    role: str,
    dagster_ui_url: str = "",
    dagster_is_loopback: bool = False,
    active_nav: str = "console",
) -> str:
    return _templates.get_template("base.html").render(
        user=SimpleNamespace(email=f"{role}@example.org", role=role),
        csrf="t",
        oidc_providers=[],
        dagster_ui_url=dagster_ui_url,
        dagster_is_loopback=dagster_is_loopback,
        active_nav=active_nav,
    )


def test_nav_key_maps_all_console_pages() -> None:
    from hios.web.deps import nav_key

    assert nav_key("/") == "home"
    assert nav_key("/console") == "console"
    assert nav_key("/console/summary") == "console"
    assert nav_key("/console/simulator") == "simulator"
    assert nav_key("/console/upload") == "upload"
    assert nav_key("/console/findings") == "findings"
    assert nav_key("/console/findings?severity=error") == "findings"
    assert nav_key("/console/results") == "results"
    assert nav_key("/console/results/abc-def") == "results"
    assert nav_key("/console/fhir") == "fhir"
    assert nav_key("/console/fhir/Observation/x") == "fhir"
    assert nav_key("/console/messages") == "messages"
    assert nav_key("/console/runs") == "runs"
    assert nav_key("/admin/users") == "users"
    assert nav_key("/admin/users/x/role") == "users"
    assert nav_key("/login") == ""
    assert nav_key("/healthz") == ""


def test_base_header_renders_all_nav_items_for_admin() -> None:
    html = _render_base(
        role="admin",
        dagster_ui_url="http://127.0.0.1:3000",
        dagster_is_loopback=True,
    )
    for text in [
        ">Console</a>",
        ">Simulator</a>",
        ">Upload</a>",
        ">Findings</a>",
        ">Results</a>",
        ">FHIR</a>",
        ">Messages</a>",
        ">Runs</a>",
        ">Dagster UI</a>",
        ">Users</a>",
    ]:
        assert text in html, f"admin nav missing: {text}"


def test_base_header_hides_operator_and_admin_items_for_viewer() -> None:
    html = _render_base(role="viewer")
    for text in [">Simulator</a>", ">Upload</a>", ">Dagster UI</a>", ">Users</a>"]:
        assert text not in html, f"viewer should not see: {text}"
    for text in [
        ">Console</a>",
        ">Findings</a>",
        ">Results</a>",
        ">FHIR</a>",
        ">Messages</a>",
        ">Runs</a>",
    ]:
        assert text in html, f"viewer nav missing: {text}"


def test_admin_loopback_hint_shown_only_when_applicable() -> None:
    hint = "The Dagster UI link points at the VM's loopback"
    assert hint in _render_base(
        role="admin",
        dagster_ui_url="http://127.0.0.1:3000",
        dagster_is_loopback=True,
    )
    assert hint not in _render_base(
        role="admin",
        dagster_ui_url="https://dagster.example.org:8443",
        dagster_is_loopback=False,
    )
    assert hint not in _render_base(
        role="viewer",
        dagster_ui_url="http://127.0.0.1:3000",
        dagster_is_loopback=True,
    )
    assert hint not in _render_base(
        role="operator",
        dagster_ui_url="http://127.0.0.1:3000",
        dagster_is_loopback=True,
    )
