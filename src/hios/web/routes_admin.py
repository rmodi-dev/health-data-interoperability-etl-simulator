"""Admin-only user management: list accounts, change roles, activate/deactivate."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from hios.auth.service import AuthError, list_users, set_user_active, set_user_role
from hios.db.session import session_scope
from hios.web.csrf import validate_csrf
from hios.web.deps import current_user, render, require_role, session_factory

router = APIRouter(prefix="/admin/users")


def _page(request: Request, *, error: str | None = None, status_code: int = 200):
    with session_scope(session_factory(request)) as session:
        users = [
            {
                "id": str(u.id),
                "email": u.email,
                "display_name": u.display_name or "",
                "role": u.role,
                "is_active": u.is_active,
                "created": u.created_at.isoformat() if u.created_at else "",
            }
            for u in list_users(session)
        ]
    return render(request, "admin/users.html", users=users, error=error, status_code=status_code)


@router.get("")
def users_page(request: Request):
    if current_user(request) is None:
        return RedirectResponse("/login", status_code=303)
    require_role(request, "admin")
    return _page(request)


@router.post("/{user_id}/role")
def change_role(
    request: Request,
    user_id: uuid.UUID,
    role: str = Form(...),
    csrf_token: str = Form(""),
):
    actor = require_role(request, "admin")
    if not validate_csrf(request, csrf_token):
        return _page(request, error="Invalid CSRF token.", status_code=403)
    try:
        with session_scope(session_factory(request)) as session:
            set_user_role(session, actor=actor, user_id=user_id, role=role)
    except AuthError as exc:
        return _page(request, error=str(exc), status_code=400)
    except LookupError:
        return _page(request, error="user not found", status_code=404)
    return RedirectResponse("/admin/users", status_code=303)


@router.post("/{user_id}/active")
def change_active(
    request: Request,
    user_id: uuid.UUID,
    active: str = Form(...),
    csrf_token: str = Form(""),
):
    actor = require_role(request, "admin")
    if not validate_csrf(request, csrf_token):
        return _page(request, error="Invalid CSRF token.", status_code=403)
    if active not in ("true", "false"):
        return _page(request, error="invalid active value", status_code=400)
    try:
        with session_scope(session_factory(request)) as session:
            set_user_active(session, actor=actor, user_id=user_id, active=active == "true")
    except AuthError as exc:
        return _page(request, error=str(exc), status_code=400)
    except LookupError:
        return _page(request, error="user not found", status_code=404)
    return RedirectResponse("/admin/users", status_code=303)
