"""Integration tests: bootstrap ensure_admin and role/active management guards."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from hios.auth.bootstrap import ensure_admin
from hios.auth.models import AuditLog
from hios.auth.service import (
    AuthError,
    register_user,
    set_user_active,
    set_user_role,
)

pytestmark = pytest.mark.integration


def test_ensure_admin_creates_account(db_session: Session) -> None:
    user, action = ensure_admin(db_session, email="root@example.org", password="pw-root")
    assert action == "created"
    assert user.role == "admin"


def test_ensure_admin_new_account_requires_password(db_session: Session) -> None:
    with pytest.raises(AuthError):
        ensure_admin(db_session, email="nopw@example.org")


def test_ensure_admin_promotes_existing_viewer(db_session: Session) -> None:
    viewer = register_user(db_session, email="promote@example.org", password="pw-p")
    user, action = ensure_admin(db_session, email="promote@example.org")
    assert action == "promoted"
    assert user.id == viewer.id
    assert user.role == "admin"
    actions = db_session.execute(select(AuditLog.action)).scalars().all()
    assert "role_change" in actions


def test_ensure_admin_idempotent(db_session: Session) -> None:
    ensure_admin(db_session, email="idem@example.org", password="pw-i")
    _user, action = ensure_admin(db_session, email="idem@example.org")
    assert action == "already_admin"


def test_set_user_role_and_audit(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="actor@example.org", password="pw-a")
    target = register_user(db_session, email="target@example.org", password="pw-t")
    set_user_role(db_session, actor=actor, user_id=target.id, role="operator")
    assert target.role == "operator"
    rows = (
        db_session.execute(select(AuditLog).where(AuditLog.action == "role_change")).scalars().all()
    )
    assert any("viewer->operator" in (r.detail or "") for r in rows)


def test_set_user_role_invalid_role(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="actor2@example.org", password="pw-a")
    target = register_user(db_session, email="target2@example.org", password="pw-t")
    with pytest.raises(AuthError):
        set_user_role(db_session, actor=actor, user_id=target.id, role="superuser")


def test_cannot_change_own_role(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="self@example.org", password="pw-s")
    with pytest.raises(AuthError):
        set_user_role(db_session, actor=actor, user_id=actor.id, role="viewer")


def test_deactivate_and_reactivate(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="actor3@example.org", password="pw-a")
    target = register_user(db_session, email="target3@example.org", password="pw-t")
    set_user_active(db_session, actor=actor, user_id=target.id, active=False)
    assert target.is_active is False
    set_user_active(db_session, actor=actor, user_id=target.id, active=True)
    assert target.is_active is True
    actions = db_session.execute(select(AuditLog.action)).scalars().all()
    assert "user_deactivated" in actions
    assert "user_activated" in actions


def test_cannot_change_own_active_status(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="self2@example.org", password="pw-s")
    with pytest.raises(AuthError):
        set_user_active(db_session, actor=actor, user_id=actor.id, active=False)


def test_unknown_user_raises_lookup(db_session: Session) -> None:
    actor, _ = ensure_admin(db_session, email="actor4@example.org", password="pw-a")
    with pytest.raises(LookupError):
        set_user_role(db_session, actor=actor, user_id=uuid.uuid4(), role="operator")
