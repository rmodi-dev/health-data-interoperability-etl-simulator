"""Local auth routes: register, login, logout (form POST + CSRF, session cookie)."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from hios.auth.service import (
    AuthError,
    authenticate,
    create_session,
    register_user,
    revoke_session,
)
from hios.db.session import session_scope
from hios.web.csrf import validate_csrf
from hios.web.deps import clear_session_cookie, render, session_factory, set_session_cookie

logger = logging.getLogger(__name__)

router = APIRouter()


def _factory(request: Request):
    return session_factory(request)


def _rate_limited(request: Request, route: str) -> bool:
    client = request.client.host if request.client else "unknown"
    key = f"{route}:{client}"
    if request.app.state.rate_limiter.allow(key):
        return False
    logger.warning("rate limit exceeded: %s", key)
    return True


@router.get("/register")
def register_form(request: Request):
    return render(request, "register.html", error=None)


@router.post("/register")
def register_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    display_name: str = Form(""),
    csrf_token: str = Form(""),
):
    if _rate_limited(request, "register"):
        return render(
            request,
            "register.html",
            error="Too many attempts. Please wait a few minutes.",
            status_code=429,
        )
    if not validate_csrf(request, csrf_token):
        return render(request, "register.html", error="Invalid CSRF token.", status_code=403)
    try:
        with session_scope(_factory(request)) as session:
            user = register_user(
                session,
                email=email,
                password=password,
                display_name=display_name or None,
            )
            _row, raw = create_session(session, user)
    except AuthError as exc:
        return render(request, "register.html", error=str(exc), status_code=400)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(request, response, raw)
    return response


@router.get("/login")
def login_form(request: Request):
    return render(request, "login.html", error=None)


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    csrf_token: str = Form(""),
):
    if _rate_limited(request, "login"):
        return render(
            request,
            "login.html",
            error="Too many attempts. Please wait a few minutes.",
            status_code=429,
        )
    if not validate_csrf(request, csrf_token):
        return render(request, "login.html", error="Invalid CSRF token.", status_code=403)
    with session_scope(_factory(request)) as session:
        user = authenticate(session, email=email, password=password)
        if user is None:
            return render(request, "login.html", error="Invalid credentials.", status_code=401)
        _row, raw = create_session(session, user)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(request, response, raw)
    return response


@router.post("/logout")
def logout_submit(request: Request, csrf_token: str = Form("")):
    if not validate_csrf(request, csrf_token):
        return render(request, "login.html", error="Invalid CSRF token.", status_code=403)
    token = request.cookies.get("hios_session")
    if token:
        with session_scope(_factory(request)) as session:
            revoke_session(session, token)
    response = RedirectResponse("/login", status_code=303)
    clear_session_cookie(response)
    return response
