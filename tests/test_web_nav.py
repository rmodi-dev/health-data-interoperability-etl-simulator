"""Unit tests for the navigation layout: bars bracket a vertical section sidebar.

Templates render directly with controlled context — no database, no network.
"""

import re
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, select_autoescape

TEMPLATES = Path(__file__).resolve().parents[1] / "src" / "hios" / "web" / "templates"


def _render(**context: object) -> str:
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
    return env.get_template("base.html").render(**base)


def _sidebar(html: str) -> str:
    return html.split('<aside class="sidebar">')[1].split("</aside>")[0]


def _top_bar(html: str) -> str:
    return html.split("<header>")[1].split("</header>")[0]


def test_sidebar_lists_sections_in_order() -> None:
    labels = re.findall(r">([^<>]+)</a>", _sidebar(_render()))
    assert labels == [
        "Dashboard",
        "Simulator",
        "Upload",
        "Findings",
        "Results",
        "FHIR",
        "Messages",
        "Runs",
        "System health",
        "Users",
    ]


def test_system_health_label_is_spelled_out() -> None:
    html = _render()
    assert ">System health</a>" in html
    assert ">Health</a>" not in html


def test_top_bar_holds_brand_identity_theme_and_session() -> None:
    html = _render()
    bar = _top_bar(html)
    assert 'class="who"' in bar
    assert 'id="theme-toggle"' in bar
    assert 'action="/logout"' in bar
    for href in ('href="/console"', 'href="/console/health"', 'href="/admin/users"'):
        assert href in _sidebar(html)
        assert href not in bar


def test_brand_is_in_the_top_bar_before_the_session_group() -> None:
    bar = _top_bar(_render())
    assert 'class="brand"' in bar
    assert 'class="brand"' not in _sidebar(_render())
    assert bar.index('class="brand"') < bar.index('class="session-bar"')


def test_bars_bracket_the_sidebar() -> None:
    html = _render()
    positions = [
        html.index("<header>"),
        html.index('<div class="shell">'),
        html.index('<aside class="sidebar">'),
        html.index("<main>"),
        html.index("<footer>"),
    ]
    assert positions == sorted(positions)


def test_viewer_sidebar_omits_operator_and_admin_sections() -> None:
    html = _render(user=SimpleNamespace(email="v@example.org", role="viewer"))
    side = _sidebar(html)
    assert "Simulator" not in side
    assert "Upload" not in side
    assert "Users" not in side
    assert "System health" in side


def test_anonymous_top_bar_offers_sign_in_and_register() -> None:
    html = _render(user=None)
    bar = _top_bar(html)
    assert 'href="/login"' in bar
    assert 'href="/register"' in bar
    assert "<nav" not in _sidebar(html)


def test_sidebar_nav_is_labelled() -> None:
    assert 'aria-label="Sections"' in _sidebar(_render())
