"""OIDC/OAuth2 redirect + callback routes (Authlib). Durable login = AppSession."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import RedirectResponse

from hios.auth.oidc import extract_identity
from hios.auth.service import AuthError, create_session, upsert_oidc_user
from hios.db.session import session_scope
from hios.web.deps import render, session_factory, set_session_cookie

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/auth")


def _client(request: Request, provider: str):
    return getattr(request.app.state.oauth, provider, None)


def _redirect_uri(request: Request, provider: str) -> str:
    base = getattr(request.app.state, "public_base_url", "")
    if base:
        return f"{base.rstrip('/')}/auth/{provider}/callback"
    return str(request.url_for("oidc_callback", provider=provider))


def _provider_failure(request: Request, provider: str, exc: Exception):
    """Log the traceback, show the operator a readable message (no secrets)."""
    logger.exception("oidc %s flow failed", provider)
    return render(
        request,
        "login.html",
        error=(
            f"{provider} sign-in failed ({type(exc).__name__}). "
            "See the api container logs for details."
        ),
        status_code=502,
    )


@router.get("/{provider}/login")
async def oidc_login(request: Request, provider: str):
    client = _client(request, provider)
    if client is None:
        return render(request, "login.html", error="Provider not configured.", status_code=404)
    try:
        return await client.authorize_redirect(request, _redirect_uri(request, provider))
    except Exception as exc:
        return _provider_failure(request, provider, exc)


@router.get("/{provider}/callback")
async def oidc_callback(request: Request, provider: str):
    client = _client(request, provider)
    if client is None:
        return render(request, "login.html", error="Provider not configured.", status_code=404)
    try:
        token = await client.authorize_access_token(request)
        if provider == "github":
            user = (await client.get("user", token=token)).json()
            emails = (await client.get("user/emails", token=token)).json()
            payload = {"user": user, "emails": emails}
        else:
            payload = token.get("userinfo") or {}
        identity = extract_identity(provider, payload)
        with session_scope(session_factory(request)) as session:
            user_row = upsert_oidc_user(session, identity=identity)
            _sess, raw = create_session(session, user_row)
    except AuthError as exc:
        return render(request, "login.html", error=str(exc), status_code=400)
    except Exception as exc:
        return _provider_failure(request, provider, exc)
    response = RedirectResponse("/", status_code=303)
    set_session_cookie(request, response, raw)
    return response
