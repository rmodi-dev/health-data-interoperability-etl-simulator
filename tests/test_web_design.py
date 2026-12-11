"""Unit tests for the design layer: nav mapping, active highlight, theme toggle, badges.

Templates are rendered directly with controlled context — no database, no network,
no dependence on ambient configuration.
"""

from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, select_autoescape

from hios.web.deps import nav_key

TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "hios" / "web" / "templates"


def _render(name: str, **context: object) -> str:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
    )
    base = {
        "user": SimpleNamespace(email="ops@example.org", role="admin"),
        "csrf": "t",
        "oidc_providers": [],
        "dagster_ui_url": "",
        "dagster_is_loopback": False,
        "active_nav": "",
    }
    base.update(context)
    return env.get_template(name).render(**base)


def test_nav_key_mapping() -> None:
    assert nav_key("/") == "home"
    assert nav_key("/console") == "console"
    assert nav_key("/console/findings") == "console"
    assert nav_key("/console/fhir/Observation/x") == "console"
    assert nav_key("/console/simulator") == "simulator"
    assert nav_key("/console/runs") == "runs"
    assert nav_key("/console/runs/abc") == "runs"
    assert nav_key("/admin/users") == "users"
    assert nav_key("/admin/users/x/role") == "users"
    assert nav_key("/login") == ""


def test_header_marks_active_nav() -> None:
    html = _render("home.html", active_nav="console")
    assert '<a href="/console" class="active" aria-current="page">' in html
    assert '<a href="/console/runs" class="active"' not in html


def test_theme_toggle_and_script_present() -> None:
    html = _render("home.html")
    assert 'id="theme-toggle"' in html
    assert "/static/theme.js" in html
    assert "hios-theme" in html  # pre-paint inline script reads the stored choice


def test_findings_severity_badge() -> None:
    rows = [
        {
            "rule_code": "DQ-01",
            "dama_dimension": "validity",
            "severity": "error",
            "field_name": "value",
            "detail": "out of range",
        }
    ]
    html = _render("console/findings.html", rows=rows, rule="", dimension="", severity="")
    assert '<span class="badge badge-error">error</span>' in html


def test_runs_status_badge() -> None:
    runs = [
        {
            "run_id": "abc12345-0000-0000-0000-000000000000",
            "job": "refresh_pipeline",
            "status": "SUCCESS",
            "start": "2026-01-01T00:00:00+00:00",
            "end": None,
        }
    ]
    html = _render("console/runs.html", available=True, error=None, runs=runs)
    assert '<span class="badge badge-success">SUCCESS</span>' in html


def test_results_status_badge() -> None:
    rows = [
        {
            "id": "x",
            "test_code": "718-7",
            "test_display": "Hemoglobin",
            "value": "13.5",
            "unit": "g/dL",
            "status": "final",
        }
    ]
    html = _render("console/results.html", rows=rows)
    assert '<span class="badge badge-final">final</span>' in html
