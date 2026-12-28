"""Unit tests for the design layer: nav mapping, active highlight, theme toggle, badges.

Templates are rendered directly with controlled context — no database, no network,
no dependence on ambient configuration.
"""

import re
from pathlib import Path
from types import SimpleNamespace

from jinja2 import Environment, FileSystemLoader, select_autoescape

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


def test_refresh_result_scopes_counts_to_this_run() -> None:
    zero = _render(
        "console/refresh_result.html",
        error=None,
        gated={"gated": 0, "passed": 0, "quarantined": 0, "findings": 0},
        curated={"created": 0},
        published={"created": 0},
    )
    assert "This run:" in zero
    assert "Nothing was pending" in zero
    busy = _render(
        "console/refresh_result.html",
        error=None,
        gated={"gated": 3, "passed": 3, "quarantined": 0, "findings": 0},
        curated={"created": 3},
        published={"created": 3},
    )
    assert "promoted=3" in busy
    assert "Nothing was pending" not in busy


def test_simulator_opts_into_swapping_error_fragments() -> None:
    import json
    import re

    html = _render("console/simulator.html", max_count=500)
    match = re.search(r"name=\"htmx-config\" content='([^']+)'", html)
    assert match, "simulator must opt in, or a 422/502 panel is invisible"
    entries = json.loads(match.group(1))["responseHandling"]
    assert any(e["code"] == "[45].." and e["swap"] is True for e in entries)


def test_findings_catalogue_link_opens_in_a_new_tab() -> None:
    html = _render("console/findings.html", rows=[], rule="", dimension="", severity="")
    assert "docs/dqa-rules.md" in html
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html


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


def test_header_marks_active_nav() -> None:
    html = _render("base.html", active_nav="console")
    assert '<a href="/console" class="active" aria-current="page">' in html
    assert '<a href="/console/runs" class="active"' not in html


def test_theme_toggle_and_script_present() -> None:
    html = _render("base.html")
    assert 'id="theme-toggle"' in html
    assert "/static/theme.js" in html
    assert "hios-theme" in html  # pre-paint inline script reads the stored choice


def test_dashboard_nav_label() -> None:
    html = _render("base.html")
    assert ">Dashboard</a>" in html
    assert ">Console</a>" not in html


def test_reachable_dagster_tool_link_opens_in_new_tab() -> None:
    html = _render(
        "console/tools.html",
        tools=[{"key": "dagster", "label": "Dagster UI", "url": "/dagster", "ok": True}],
    )
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html


def test_unreachable_dagster_tool_offers_an_alert_not_a_tab() -> None:
    html = _render(
        "console/tools.html",
        tools=[{"key": "dagster", "label": "Dagster UI", "url": "/dagster", "ok": False}],
    )
    assert 'target="_blank"' not in html
    assert 'hx-get="/console/tools/dagster/alert"' in html


def test_upload_result_separates_file_totals_from_this_run() -> None:
    html = _render(
        "console/upload_result.html",
        error=None,
        filename="f.hl7",
        protocol="hl7",
        messages=1,
        rejected=0,
        ack_ok_label="aa",
        ack_bad_label="ae",
        ack_ok=1,
        ack_bad=0,
        summary={"landed": 1, "staged": 1, "quarantined": 1, "parse_failed": 0},
        gate={"gated": 0, "passed": 0, "quarantined": 0, "findings": 0},
        new_landed=0,
    )
    assert "quarantined (total)" in html
    assert "This upload:" in html
    assert "Nothing was pending" in html
    assert "quarantined=0" in html


def test_upload_result_names_the_fired_rules_and_plain_ack_words() -> None:
    html = _render(
        "console/upload_result.html",
        error=None,
        filename="f.hl7",
        protocol="hl7",
        messages=1,
        rejected=0,
        ack_ok_label="aa",
        ack_bad_label="ae",
        ack_ok=1,
        ack_bad=0,
        summary={"landed": 1, "staged": 1, "quarantined": 1, "parse_failed": 0},
        gate={"gated": 1, "passed": 0, "quarantined": 1, "findings": 1},
        new_landed=1,
        rule_codes=["DQ-05"],
    )
    assert '<span class="badge badge-error">DQ-05</span>' in html
    assert "1 accepted, 0 refused" in html
    assert "aa=1" in html


def test_upload_page_puts_reference_material_before_the_result_region() -> None:
    html = _render(
        "console/upload.html",
        max_bytes=1024 * 1024,
        max_messages=500,
        samples=("hl7_valid.hl7", "astm_valid.astm"),
    )
    samples = html.index("Samples:")
    # Anchor on the upload form itself: base.html renders a logout form first.
    form = html.index('hx-post="/console/upload"')
    button = html.index(">Upload</button>")
    hint = html.index('class="hint"')
    result = html.index('id="upload-result"')
    assert samples < form < button < hint < result


def test_findings_link_appears_only_when_something_is_quarantined() -> None:
    def render(quarantined: int) -> str:
        return _render(
            "console/upload_result.html",
            error=None,
            filename="f.hl7",
            protocol="hl7",
            messages=1,
            rejected=0,
            ack_ok_label="aa",
            ack_bad_label="ae",
            ack_ok=1,
            ack_bad=0,
            summary={"landed": 1, "staged": 1, "quarantined": quarantined, "parse_failed": 0},
            gate={"gated": 0, "passed": 0, "quarantined": 0, "findings": 0},
            new_landed=0,
        )

    assert "Review DQA findings" in render(1)
    assert "Review DQA findings" not in render(0)


def test_upload_page_offers_every_sample_for_download() -> None:
    html = _render(
        "console/upload.html",
        max_bytes=1024 * 1024,
        max_messages=500,
        samples=("hl7_valid.hl7", "astm_valid.astm"),
    )
    assert 'href="/console/upload/sample/hl7_valid.hl7"' in html
    assert 'href="/console/upload/sample/astm_valid.astm"' in html
    assert html.count(" download>") == 2


def test_only_an_unreachable_tool_carries_a_visible_down_badge() -> None:
    tools = [
        {"key": "dagster", "label": "Dagster UI", "url": "/dagster", "ok": False},
        {"key": "prometheus", "label": "Prometheus", "url": "/prometheus", "ok": True},
    ]
    html = _render("console/tools.html", tools=tools)
    assert html.count('<span class="badge badge-failure">down</span>') == 1
    all_up = _render("console/tools.html", tools=[{**t, "ok": True} for t in tools])
    assert "badge-failure" not in all_up


def test_mixed_tool_states_scope_the_new_tab_attribute_per_tool() -> None:
    """Runs without a database, so the mixed up/down case is guarded before push."""
    html = _render(
        "console/tools.html",
        tools=[
            {"key": "dagster", "label": "Dagster UI", "url": "/dagster", "ok": False},
            {"key": "prometheus", "label": "Prometheus", "url": "/prometheus", "ok": True},
        ],
    )
    dagster = re.search(r'<a href="/dagster"[^>]*>', html)
    prometheus = re.search(r'<a href="/prometheus"[^>]*>', html)
    assert dagster is not None
    assert prometheus is not None
    assert re.search(r"\starget\s*=", dagster.group(0)) is None
    assert 'hx-get="/console/tools/dagster/alert"' in dagster.group(0)
    assert 'target="_blank"' in prometheus.group(0)


def test_unreachable_page_gives_chrome_remedy_and_a_way_back() -> None:
    html = _render(
        "console/tool_unreachable.html",
        label="Dagster UI",
        remedy="make dagster-up",
        detail="[Errno 111] Connection refused",
    )
    assert "upstream unreachable: [Errno 111] Connection refused" in html
    assert "make dagster-up" in html
    assert 'href="/console"' in html
    assert 'id="theme-toggle"' in html


def test_each_tool_alert_names_only_its_own_remedy() -> None:
    for key, label, own, other in (
        ("dagster", "Dagster UI", "make dagster-up", "make up"),
        ("prometheus", "Prometheus", "make up", "make dagster-up"),
    ):
        html = _render("console/tool_alert.html", label=label, key=key, remedy=own)
        assert own in html
        assert other not in html


def test_tool_alert_polls_itself_so_recovery_clears_it() -> None:
    html = _render("console/tool_alert.html", label="Dagster UI", key="dagster")
    tag = re.search(r"<p\b[^>]*>", html)
    assert tag is not None
    assert 'hx-get="/console/tools/dagster/alert"' in tag.group(0)
    assert 'hx-trigger="every 5s"' in tag.group(0)
    assert 'hx-swap="outerHTML"' in tag.group(0)


def test_runs_dagster_link_opens_in_new_tab() -> None:
    html = _render(
        "console/runs.html",
        dagster_ui_url="https://dagster.example.org:8443",
        available=True,
        runs=[],
    )
    assert 'target="_blank"' in html
    assert 'rel="noopener noreferrer"' in html


def test_runs_page_has_no_ssh_hint() -> None:
    # The proxy serves the tools same-origin, so no SSH-forward reminder is needed.
    html = _render(
        "console/runs.html",
        dagster_ui_url="/dagster",
        available=True,
        runs=[],
    )
    assert 'class="hint"' not in html
