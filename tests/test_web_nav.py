"""Unit tests for the navigation layout: bars bracket a vertical section sidebar.

Templates render directly with controlled context — no database, no network.
The stylesheet is checked for the layout invariants that are easy to regress.
"""

import re
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, select_autoescape

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "src" / "hios" / "web" / "templates"
STYLESHEET = REPO_ROOT / "src" / "hios" / "web" / "static" / "app.css"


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
        html.index('<div class="shell'),
        html.index('<aside class="sidebar">'),
        html.index("<main>"),
        html.index("<footer>"),
    ]
    assert positions == sorted(positions)


def test_signed_out_pages_have_no_sidebar() -> None:
    html = _render(user=None)
    assert '<aside class="sidebar">' not in html
    assert 'class="shell shell--plain"' in html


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


def test_sidebar_nav_is_labelled() -> None:
    assert 'aria-label="Sections"' in _sidebar(_render())


def test_breakpoints_and_pinned_sidebar() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    assert re.findall(r"@media \(max-width: (\d+)px\)", css) == ["519"]
    narrow = css.split("@media (max-width: 519px) {")[1]
    assert "position: static" not in narrow
    assert "position: sticky; top: var(--topbar-height)" in css


def test_panning_belongs_to_the_table_wrapper_not_the_page() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    wrapper = css.split(".table-wrap {")[1].split("}")[0]
    assert "overflow-x: auto" in wrapper
    table_block = css.split("\ntable {")[1].split("}")[0]
    assert "overflow-x" not in table_block
    assert "display: block" not in table_block
    assert "max-content" not in table_block
    assert "min-width: var(--table-min-width)" in table_block


def test_no_grid_track_can_grow_to_its_content() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    tracks = re.findall(r"grid-template-columns: ([^;]+);", css)
    assert tracks, "expected grid track declarations"
    for declaration in tracks:
        if "auto-fit" in declaration:
            continue  # the metric cards size themselves to the space available
        assert "1fr" not in declaration.replace("minmax(0, 1fr)", ""), declaration
    assert ".shell--plain { grid-template-columns: minmax(0, 1fr); }" in css
    for selector in (".shell {", "\nmain {", ".table-wrap {"):
        block = css.split(selector)[1].split("}")[0]
        assert "min-width: 0" in block, selector


def test_tables_scroll_vertically_at_every_viewport_size() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    assert "@media (max-height" not in css
    wrap = css.split(".table-wrap {")
    # The unconditional rule (not inside a media query) carries max-height.
    found = any("max-height" in block.split("}")[0] for block in wrap[1:])
    assert found
    head = css.split("thead th {")[1].split("}")[0]
    assert "position: sticky" in head


def test_body_centring_is_the_default_and_only_signed_in_pages_align_left() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    main_block = css.split("\nmain {")[1].split("}")[0]
    assert "margin: 0 auto" in main_block
    assert ".shell:not(.shell--plain) main { margin: 0; }" in css
    narrow = css.split("@media (max-width: 519px) {")[1]
    assert ".shell:not(.shell--plain) main { margin: 0 auto; }" in narrow


def test_users_actions_cell_stays_on_one_line() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    rule = css.split("td.actions {")[1].split("}")[0]
    assert "white-space: nowrap" in rule
    users = (TEMPLATES / "admin" / "users.html").read_text(encoding="utf-8")
    assert users.count('<td class="actions">') == 1
    assert users.index('<td class="actions">') < users.index('name="role"')


def test_sidebar_loads_tool_links_and_reserves_an_alert_region() -> None:
    html = _render()
    side = _sidebar(html)
    assert 'id="tool-links"' in side
    assert 'hx-get="/console/tools"' in side
    assert 'id="tool-alert"' in html
    assert html.index('id="tool-alert"') > html.index("<main>")


def test_nav_and_alert_share_one_tool_state_cadence() -> None:
    """Two cadences would let the nav and the alert disagree about a tool."""
    assert 'hx-trigger="load, every 5s"' in _sidebar(_render())
    alert = (TEMPLATES / "console" / "tool_alert.html").read_text(encoding="utf-8")
    assert 'hx-trigger="every 5s"' in alert


def test_tool_alert_region_is_a_bottom_banner_hidden_when_empty() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    region = css.split("#tool-alert {")[1].split("}")[0]
    assert "position: fixed" in region
    assert "bottom: 0" in region
    assert "#tool-alert:empty { display: none; }" in css
    assert '<div id="tool-alert"></div>' in _render()


def test_tool_links_wrapper_is_not_a_flex_item() -> None:
    css = STYLESHEET.read_text(encoding="utf-8")
    rule = css.split("#tool-links {")[1].split("}")[0]
    assert "display: contents" in rule


def test_tool_links_render_inline_before_the_first_poll() -> None:
    side = _sidebar(_render(dagster_ui_url="/dagster", prometheus_url="/prometheus"))
    inner = side.split('id="tool-links"')[1].split("</span>")[0]
    assert inner.count("<a ") == 2
    assert 'href="/dagster"' in inner
    assert 'href="/prometheus"' in inner


def test_every_table_is_wrapped_for_panning() -> None:
    for path in sorted(TEMPLATES.rglob("*.html")):
        text = path.read_text(encoding="utf-8")
        tables = text.count("<table>")
        if tables == 0:
            continue
        assert text.count('<div class="table-wrap">') == tables, path.name
        assert text.index('<div class="table-wrap">') < text.index("<table>"), path.name
