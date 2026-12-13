"""Unit tests: anonymous callers are sent to sign-in, never shown raw JSON or a
swapped login page; and the page chrome that supports it. No database needed.
"""

import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from jinja2 import Environment, FileSystemLoader, select_autoescape

from hios.web.app import create_app

REPO_ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = REPO_ROOT / "src" / "hios" / "web" / "templates"


def test_anonymous_form_post_redirects_to_sign_in() -> None:
    with TestClient(create_app()) as client:
        r = client.post(
            f"/admin/users/{uuid.uuid4()}/role",
            data={"role": "operator"},
            follow_redirects=False,
        )
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_anonymous_htmx_replay_gets_hx_redirect() -> None:
    with TestClient(create_app()) as client:
        r = client.post(
            f"/console/messages/{uuid.uuid4()}/replay",
            headers={"HX-Request": "true"},
        )
    assert r.status_code == 401
    assert r.headers["hx-redirect"] == "/login"
    assert r.text == ""


def test_anonymous_htmx_run_trigger_gets_hx_redirect() -> None:
    with TestClient(create_app()) as client:
        r = client.post("/console/runs", data={"count": 3}, headers={"HX-Request": "true"})
    assert r.status_code == 401
    assert r.headers["hx-redirect"] == "/login"


def test_anonymous_htmx_upload_gets_hx_redirect() -> None:
    with TestClient(create_app()) as client:
        r = client.post(
            "/console/upload",
            files={"file": ("f.hl7", b"MSH|^~\\&|A|B|C|D|20260101||ORU^R01|X|P|2.5.1\r")},
            headers={"HX-Request": "true"},
        )
    assert r.status_code == 401
    assert r.headers["hx-redirect"] == "/login"


@pytest.mark.parametrize("path", ["/whoami", "/admin/ping"])
def test_json_endpoints_keep_their_json_401(path: str) -> None:
    with TestClient(create_app()) as client:
        r = client.get(path)
    assert r.status_code == 401
    assert r.json() == {"detail": "sign in required"}


def test_signout_broadcast_script_is_wired() -> None:
    script = (REPO_ROOT / "src" / "hios" / "web" / "static" / "session.js").read_text(
        encoding="utf-8"
    )
    base = (TEMPLATES / "base.html").read_text(encoding="utf-8")
    assert "/static/session.js" in base
    assert "hios-session-ended" in script
    assert '"storage"' in script
    assert 'form[action="/logout"]' in script


def test_dashboard_title_matches_the_nav_label() -> None:
    env = Environment(
        loader=FileSystemLoader(str(TEMPLATES)),
        autoescape=select_autoescape(["html"]),
    )
    html = env.get_template("console/dashboard.html").render(
        user=SimpleNamespace(email="ops@example.org", role="admin"),
        csrf="t",
        oidc_providers=[],
        dagster_ui_url="",
        dagster_is_loopback=False,
        active_nav="console",
        counts={"raw": 0, "stg": 0, "core": 0, "fhir": 0, "findings": 0},
        severities=[],
    )
    assert "<title>Dashboard · HIOS</title>" in html
