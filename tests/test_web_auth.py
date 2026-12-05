"""Acceptance tests: register/login/logout, CSRF, cookie flags, role guards."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from hios.auth.service import register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    factory = build_session_factory(pg_engine)
    with TestClient(create_app(session_factory=factory)) as c:
        yield c


def _csrf(client: TestClient, path: str) -> str:
    client.get(path)
    return client.cookies["hios_csrf"]


def test_register_login_logout_flow(client: TestClient) -> None:
    token = _csrf(client, "/register")
    r = client.post(
        "/register",
        data={"email": "web@example.org", "password": "pw-web-1", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.status_code == 303
    assert client.get("/whoami").json()["email"] == "web@example.org"
    logout = client.post(
        "/logout", data={"csrf_token": client.cookies["hios_csrf"]}, follow_redirects=False
    )
    assert logout.status_code == 303
    assert client.get("/whoami").status_code == 401


def test_login_rejects_wrong_password(client: TestClient) -> None:
    token = _csrf(client, "/register")
    client.post(
        "/register", data={"email": "web2@example.org", "password": "pw-web-2", "csrf_token": token}
    )
    client.post("/logout", data={"csrf_token": client.cookies["hios_csrf"]})
    token = _csrf(client, "/login")
    r = client.post(
        "/login", data={"email": "web2@example.org", "password": "wrong", "csrf_token": token}
    )
    assert r.status_code == 401


def test_csrf_required_on_post(client: TestClient) -> None:
    client.get("/register")
    r = client.post("/register", data={"email": "x@example.org", "password": "pw-x"})
    assert r.status_code == 403


def test_role_guard_admin_only(client: TestClient, pg_engine) -> None:
    token = _csrf(client, "/register")
    client.post(
        "/register", data={"email": "viewer@example.org", "password": "pw-v", "csrf_token": token}
    )
    assert client.get("/admin/ping").status_code == 403
    client.post("/logout", data={"csrf_token": client.cookies["hios_csrf"]})
    factory: sessionmaker[Session] = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        register_user(session, email="admin@example.org", password="pw-a", role="admin")
    token = _csrf(client, "/login")
    client.post(
        "/login", data={"email": "admin@example.org", "password": "pw-a", "csrf_token": token}
    )
    assert client.get("/admin/ping").json() == {"ok": True}


def test_session_cookie_flags(client: TestClient) -> None:
    token = _csrf(client, "/register")
    r = client.post(
        "/register",
        data={"email": "flags@example.org", "password": "pw-f", "csrf_token": token},
        follow_redirects=False,
    )
    set_cookie = r.headers["set-cookie"]
    assert "HttpOnly" in set_cookie
    assert "SameSite=lax" in set_cookie
