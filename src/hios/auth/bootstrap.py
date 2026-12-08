"""Bootstrap the first admin: create the account, or promote an existing one."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from hios.auth.models import AppUser
from hios.auth.service import AuthError, record_audit, register_user


def ensure_admin(
    session: Session, *, email: str, password: str | None = None
) -> tuple[AppUser, str]:
    """Return (user, action) where action is created / promoted / already_admin.

    A password is required only when creating a new account; when promoting an
    existing account the password argument is ignored (credentials unchanged).
    """
    email = email.strip().lower()
    existing = session.execute(select(AppUser).where(AppUser.email == email)).scalar_one_or_none()
    if existing is None:
        if not password:
            raise AuthError("a password is required to create a new account")
        user = register_user(session, email=email, password=password, role="admin")
        return user, "created"
    if existing.role == "admin":
        return existing, "already_admin"
    old = existing.role
    existing.role = "admin"
    session.flush()
    record_audit(session, existing.id, "role_change", f"{old}->admin via bootstrap")
    return existing, "promoted"
