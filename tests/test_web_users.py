"""Acceptance tests: admin-only users page, role changes, deactivation, guards."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from hios.auth.models import AppUser
from hios.auth.service import create_session, register_user
from hios.db.session import build_session_factory, session_scope
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def admin_client(pg_engine) -> Iterator[tuple[TestClient, str, str]]:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        admin = register_user(session, email="admin@example.org", password="pw-a", role="admin")
        target = register_user(session, email="target@example.org", password="pw-t")
        _row, raw = create_session(session, admin)
        admin_id, target_id = str(admin.id), str(target.id)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        client.get("/console/users")
        yield client, admin_id, target_id


def _user_state(pg_engine, email: str) -> tuple[str, bool]:
    with session_scope(build_session_factory(pg_engine)) as session:
        role, active = session.execute(
            select(AppUser.role, AppUser.is_active).where(AppUser.email == email)
        ).one()
        return role, active


def test_users_page_requires_admin(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    with session_scope(factory) as session:
        viewer = register_user(session, email="viewer@example.org", password="pw-v")
        _row, raw = create_session(session, viewer)
    with TestClient(create_app(session_factory=factory)) as client:
        client.cookies.set("hios_session", raw)
        assert client.get("/console/users").status_code == 403


def test_admin_lists_and_changes_role(admin_client, pg_engine) -> None:
    client, _admin_id, target_id = admin_client
    page = client.get("/console/users")
    assert page.status_code == 200
    assert "target@example.org" in page.text
    r = client.post(
        f"/console/users/{target_id}/role",
        data={"role": "operator", "csrf_token": client.cookies["hios_csrf"]},
        follow_redirects=False,
    )
    assert r.status_code == 303
    role, _active = _user_state(pg_engine, "target@example.org")
    assert role == "operator"


def test_admin_deactivates_user(admin_client, pg_engine) -> None:
    client, _admin_id, target_id = admin_client
    r = client.post(
        f"/console/users/{target_id}/active",
        data={"active": "false", "csrf_token": client.cookies["hios_csrf"]},
        follow_redirects=False,
    )
    assert r.status_code == 303
    _role, active = _user_state(pg_engine, "target@example.org")
    assert active is False


def test_users_post_requires_csrf(admin_client) -> None:
    client, _admin_id, target_id = admin_client
    r = client.post(f"/console/users/{target_id}/role", data={"role": "operator"})
    assert r.status_code == 403


def test_self_demote_rejected(admin_client) -> None:
    client, admin_id, _target_id = admin_client
    r = client.post(
        f"/console/users/{admin_id}/role",
        data={"role": "viewer", "csrf_token": client.cookies["hios_csrf"]},
    )
    assert r.status_code == 400
