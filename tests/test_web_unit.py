"""Unit tests for the web foundation (no database, no network)."""

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader
from starlette.requests import Request
from starlette.routing import Route

from hios.web.app import create_app
from hios.web.csrf import new_csrf_token, validate_csrf
from hios.web.deps import nav_key
from hios.web.routes_auth import router as auth_router
from hios.web.runs import parse_runs

_WEB_TEMPLATES = Path(__file__).parents[1] / "src" / "hios" / "web" / "templates"
_templates = Environment(loader=FileSystemLoader(str(_WEB_TEMPLATES)), autoescape=True)


def _request_with_cookie(value: str) -> Request:
    return Request({"type": "http", "headers": [(b"cookie", f"hios_csrf={value}".encode())]})


def _render(name: str, **context: object) -> str:
    base = {
        "user": SimpleNamespace(email="ops@example.org", role="admin"),
        "csrf": "t",
        "oidc_providers": [],
        "dagster_ui_url": "",
        "dagster_is_loopback": False,
        "active_nav": "console",
    }
    base.update(context)
    return _templates.get_template(name).render(**base)


def test_reference_range_is_empty_when_either_bound_is_absent() -> None:
    """The dash branch had no range-less row to observe on the VM."""
    from decimal import Decimal

    from hios.web.queries import _range_text

    assert _range_text(None, None) == ""
    assert _range_text(Decimal("12.000000"), None) == ""
    assert _range_text(None, Decimal("16.000000")) == ""
    assert _range_text(Decimal("12.000000"), Decimal("16.000000")) == "12–16"


def test_access_log_config_carries_timestamps_and_every_access_field() -> None:
    from hios.web.__main__ import log_config

    formatters = log_config()["formatters"]
    assert "%(asctime)s" in formatters["access"]["fmt"]
    assert "%(asctime)s" in formatters["default"]["fmt"]
    for field in ("%(client_addr)s", "%(request_line)s", "%(status_code)s"):
        assert field in formatters["access"]["fmt"]
    assert formatters["access"]["datefmt"]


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
        assert client.get("/logout").status_code == 405
        assert client.get("/whoami").status_code == 401
        assert client.get("/admin/ping").status_code == 401


def test_anonymous_root_redirects_to_login() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/", follow_redirects=False)
        assert r.status_code == 303
        assert r.headers["location"] == "/login"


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


def test_nav_key_mapping() -> None:
    assert nav_key("/") == ""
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


def test_tool_links_are_role_gated_and_no_ssh_hint_remains() -> None:
    """ADR 0006: the tools are served same-origin, so no SSH-forward reminder.

    Imports are function-local so this stays a single bounded edit and does not
    disturb the module's import block.
    """
    from hios.auth.models import AppUser
    from hios.web.deps import TOOL_LABELS, tool_links

    def render_for(role: str | None) -> str:
        links = tool_links(None if role is None else AppUser(role=role))
        tools = [
            {"key": key, "label": TOOL_LABELS[key], "url": url, "ok": True}
            for key, url in links.items()
            if url
        ]
        return _templates.get_template("console/tools.html").render(tools=tools)

    assert "loopback" not in render_for("admin")
    assert 'href="/dagster"' in render_for("operator")
    assert 'href="/dagster"' in render_for("admin")
    assert 'href="/dagster"' not in render_for("viewer")
    assert 'href="/dagster"' not in render_for(None)
    assert 'href="/prometheus"' in render_for("admin")
    assert 'href="/prometheus"' not in render_for("operator")
    assert 'href="/prometheus"' not in render_for("viewer")


def test_header_marks_active_nav() -> None:
    html = _render("base.html", active_nav="console")
    assert '<a href="/console" class="active" aria-current="page">' in html
    assert '<a href="/console/runs" class="active"' not in html


def test_theme_toggle_and_script_present() -> None:
    html = _render("base.html")
    assert 'id="theme-toggle"' in html
    assert "/static/theme.js" in html
    assert "hios-theme" in html
