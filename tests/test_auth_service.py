"""Integration tests: register/login/session/audit/revoke against real Postgres."""

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from hios.auth.models import AuditLog
from hios.auth.service import (
    AuthError,
    authenticate,
    create_session,
    register_user,
    resolve_session,
    revoke_session,
)

pytestmark = pytest.mark.integration


def test_register_login_session_audit_revoke(db_session: Session) -> None:
    user = register_user(
        db_session, email="Op@Example.org", password="s3cret-pass", role="operator"
    )
    assert user.email == "op@example.org"
    assert authenticate(db_session, email="op@example.org", password="wrong") is None
    logged = authenticate(db_session, email="op@example.org", password="s3cret-pass")
    assert logged is not None and logged.id == user.id
    _row, raw = create_session(db_session, logged)
    assert resolve_session(db_session, raw) is not None
    assert revoke_session(db_session, raw) is True
    assert resolve_session(db_session, raw) is None
    actions = db_session.execute(select(AuditLog.action)).scalars().all()
    assert {"register", "login", "logout"} <= set(actions)


def test_duplicate_email_rejected(db_session: Session) -> None:
    register_user(db_session, email="dup@example.org", password="pw-one")
    with pytest.raises(AuthError):
        register_user(db_session, email="DUP@example.org", password="pw-two")


def test_inactive_user_cannot_login(db_session: Session) -> None:
    user = register_user(db_session, email="off@example.org", password="pw-three")
    user.is_active = False
    db_session.flush()
    assert authenticate(db_session, email="off@example.org", password="pw-three") is None
