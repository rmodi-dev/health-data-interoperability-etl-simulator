"""Proxy access control: the session and role gate is the only control (ADR 0006).

Anonymous cases are unit tests (no session cookie means no database connection).
Role cases are integration tests; the upstream call is replaced so no Dagster or
Prometheus process is needed. The fake upstream deliberately sends stale framing
headers so the drop-and-recompute behaviour is actually exercised.
"""

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web import routes_proxy
from hios.web.app import create_app

BODY = b"upstream-ok"


def test_anonymous_dagster_redirects_to_sign_in() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/dagster/", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_anonymous_prometheus_redirects_to_sign_in() -> None:
    with TestClient(create_app()) as client:
        r = client.get("/prometheus/graph", follow_redirects=False)
    assert r.status_code == 303
    assert r.headers["location"] == "/login"


def test_signout_listener_injected_only_into_html_head() -> None:
    html = b"<html><head><title>t</title></head><body>x</body></html>"
    out = routes_proxy._with_signout_listener(html, "text/html; charset=utf-8")
    assert b"/static/session.js" in out
    assert out.index(b"/static/session.js") < out.index(b"</head>")
    assert routes_proxy._with_signout_listener(b'{"a":1}', "application/json") == b'{"a":1}'
    assert routes_proxy._with_signout_listener(b"no head here", "text/html") == b"no head here"


def _fake_send(method: str, url: str, body: bytes, headers: dict[str, str]) -> SimpleNamespace:
    """Stale framing on purpose: httpx has already decoded the body by this point."""
    return SimpleNamespace(
        content=BODY,
        status_code=200,
        headers={
            "content-type": "text/html",
            "content-length": "999",
            "content-encoding": "gzip",
            "connection": "keep-alive",
        },
    )


@pytest.fixture
def proxy_client(pg_engine, monkeypatch) -> Iterator[TestClient]:
    monkeypatch.setattr(routes_proxy, "_send", _fake_send)
    factory = build_session_factory(pg_engine)
    with TestClient(create_app(session_factory=factory)) as client:
        yield client


def _sign_in(client: TestClient, pg_engine, role: str, email: str) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        user = register_user(session, email=email, password="pw-p", role=role)
        _row, raw = create_session(session, user)
    client.cookies.set("hios_session", raw)


@pytest.mark.integration
def test_viewer_cannot_reach_dagster(proxy_client: TestClient, pg_engine) -> None:
    _sign_in(proxy_client, pg_engine, "viewer", "pv@example.org")
    assert proxy_client.get("/dagster/").status_code == 403


@pytest.mark.integration
def test_operator_reaches_dagster(proxy_client: TestClient, pg_engine) -> None:
    _sign_in(proxy_client, pg_engine, "operator", "po@example.org")
    r = proxy_client.get("/dagster/")
    assert r.status_code == 200
    assert r.content == BODY
    names = {k.lower() for k in r.headers}
    # The upstream's stale framing is dropped; the response states its own length.
    assert r.headers["content-length"] == str(len(BODY))
    assert "content-encoding" not in names
    assert "connection" not in names


@pytest.mark.integration
def test_viewer_cannot_reach_prometheus(proxy_client: TestClient, pg_engine) -> None:
    _sign_in(proxy_client, pg_engine, "viewer", "pv2@example.org")
    assert proxy_client.get("/prometheus/graph").status_code == 403


@pytest.mark.integration
def test_operator_cannot_reach_prometheus(proxy_client: TestClient, pg_engine) -> None:
    _sign_in(proxy_client, pg_engine, "operator", "po2@example.org")
    assert proxy_client.get("/prometheus/graph").status_code == 403


@pytest.mark.integration
def test_admin_reaches_prometheus(proxy_client: TestClient, pg_engine) -> None:
    _sign_in(proxy_client, pg_engine, "admin", "pa@example.org")
    assert proxy_client.get("/prometheus/graph").status_code == 200


@pytest.mark.integration
def test_proxied_page_carries_the_signout_listener(
    proxy_client: TestClient, pg_engine, monkeypatch
) -> None:
    html = b"<html><head><title>Dagster</title></head><body>app</body></html>"
    monkeypatch.setattr(
        routes_proxy,
        "_send",
        lambda *a, **k: SimpleNamespace(
            content=html, status_code=200, headers={"content-type": "text/html"}
        ),
    )
    _sign_in(proxy_client, pg_engine, "operator", "po3@example.org")
    r = proxy_client.get("/dagster/")
    assert b"/static/session.js" in r.content
    assert r.headers["content-length"] == str(len(r.content))


@pytest.mark.integration
def test_dead_upstream_returns_a_usable_page_not_bare_text(
    proxy_client: TestClient, pg_engine, monkeypatch
) -> None:
    def _refuse(*a: object, **k: object) -> SimpleNamespace:
        raise OSError("[Errno 111] Connection refused")

    monkeypatch.setattr(routes_proxy, "_send", _refuse)
    _sign_in(proxy_client, pg_engine, "operator", "pd@example.org")
    r = proxy_client.get("/dagster/")
    assert r.status_code == 502
    assert "upstream unreachable" in r.text
    assert "make dagster-up" in r.text
    assert 'href="/console"' in r.text
    assert 'id="theme-toggle"' in r.text


def test_signout_listener_carries_the_upstream_csp_nonce() -> None:
    """Dagster's CSP uses strict-dynamic, so an injected script needs the nonce."""
    html = b"<html><head><title>t</title></head><body>x</body></html>"
    csp = "script-src 'nonce-abc123DEF' 'unsafe-inline' https: 'strict-dynamic'"
    out = routes_proxy._with_signout_listener(html, "text/html", csp)
    assert b'nonce="abc123DEF"' in out
    assert b"/static/session.js" in out
    # No nonce in the policy means no nonce attribute, never a fabricated one.
    assert b"nonce=" not in routes_proxy._with_signout_listener(html, "text/html", "")
    # A value that could break out of the attribute is not matched at all.
    hostile = "script-src 'nonce-abc\"onload=alert(1)'"
    assert b"onload" not in routes_proxy._with_signout_listener(html, "text/html", hostile)
