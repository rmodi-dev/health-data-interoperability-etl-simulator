"""Double-submit-cookie CSRF protection, layered on SameSite=Lax session cookies."""

from __future__ import annotations

import hmac
import secrets

from fastapi import Request

CSRF_COOKIE = "hios_csrf"
CSRF_FIELD = "csrf_token"


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def validate_csrf(request: Request, form_value: str | None) -> bool:
    cookie = request.cookies.get(CSRF_COOKIE)
    if not cookie or not form_value:
        return False
    return hmac.compare_digest(cookie, form_value)
