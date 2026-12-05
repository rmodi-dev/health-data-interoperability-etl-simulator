"""Auth service: register/login, server-side sessions, roles, audit. Never commits."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from hios.auth.models import ROLES, AppSession, AppUser, AuditLog
from hios.auth.passwords import hash_password, verify_password
from hios.auth.tokens import new_token, token_sha256

ROLE_ORDER = {role: i for i, role in enumerate(ROLES)}


class AuthError(ValueError):
    """Registration or authentication failure."""


def record_audit(
    session: Session, user_id: uuid.UUID | None, action: str, detail: str | None = None
) -> None:
    session.add(AuditLog(id=uuid.uuid4(), user_id=user_id, action=action, detail=detail))
    session.flush()


def register_user(
    session: Session,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
    role: str = "viewer",
) -> AppUser:
    email = email.strip().lower()
    if not email or "@" not in email:
        raise AuthError("a valid email is required")
    if role not in ROLE_ORDER:
        raise AuthError(f"unknown role {role!r}")
    existing = session.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
    if existing is not None:
        raise AuthError("email already registered")
    user = AppUser(
        id=uuid.uuid4(),
        email=email,
        password_hash=hash_password(password),
        display_name=display_name,
        role=role,
    )
    session.add(user)
    session.flush()
    record_audit(session, user.id, "register", f"role={role}")
    return user


def authenticate(session: Session, *, email: str, password: str) -> AppUser | None:
    user = session.execute(
        select(AppUser).where(AppUser.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None or not user.is_active or user.password_hash is None:
        return None
    if not verify_password(user.password_hash, password):
        return None
    return user


def create_session(
    session: Session, user: AppUser, *, ttl_hours: int = 12
) -> tuple[AppSession, str]:
    raw = new_token()
    row = AppSession(
        id=uuid.uuid4(),
        user_id=user.id,
        token_sha256=token_sha256(raw),
        expires_at=datetime.now(UTC) + timedelta(hours=ttl_hours),
    )
    session.add(row)
    session.flush()
    record_audit(session, user.id, "login")
    return row, raw


def resolve_session(session: Session, raw_token: str) -> AppUser | None:
    row = session.execute(
        select(AppSession).where(AppSession.token_sha256 == token_sha256(raw_token))
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None or row.expires_at <= datetime.now(UTC):
        return None
    user = session.get(AppUser, row.user_id)
    if user is None or not user.is_active:
        return None
    return user


def revoke_session(session: Session, raw_token: str) -> bool:
    row = session.execute(
        select(AppSession).where(AppSession.token_sha256 == token_sha256(raw_token))
    ).scalar_one_or_none()
    if row is None or row.revoked_at is not None:
        return False
    row.revoked_at = datetime.now(UTC)
    session.flush()
    record_audit(session, row.user_id, "logout")
    return True


def require_role(user: AppUser, minimum: str) -> None:
    if ROLE_ORDER[user.role] < ROLE_ORDER[minimum]:
        raise PermissionError(f"role {user.role!r} insufficient; requires {minimum!r}")
