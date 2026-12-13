"""Request helpers: session cookie, current user, role guards, template rendering."""

from __future__ import annotations

from urllib.parse import urlparse

from fastapi import HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, sessionmaker

from hios.auth.models import AppUser
from hios.auth.service import require_role as _require_role
from hios.db.session import build_engine, build_session_factory
from hios.web.csrf import CSRF_COOKIE, new_csrf_token

SESSION_COOKIE = "hios_session"
SESSION_MAX_AGE = 12 * 3600

LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1", "0.0.0.0"})


class SignInRequired(Exception):
    """An anonymous caller reached a route that needs a session.

    Raised instead of returning a response so guards stay one-liners inside
    handlers. The application turns it into a sign-in redirect for browser and
    htmx callers, and into a JSON 401 for the JSON endpoints.
    """


def is_loopback_url(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return not host or host in LOOPBACK_HOSTS or host.endswith(".localhost")


def public_dagster_url(url: str) -> str:
    """The Dagster UI link for non-admins: "" when it points at loopback.

    A loopback URL resolves to the visitor's own device, so showing it to a remote
    or public visitor is a dead link.
    """
    return "" if is_loopback_url(url) else url


def dagster_link(url: str, user: AppUser | None) -> str:
    """Dagster UI URL to show this user.

    Admins keep the link even on loopback (they reach it via an SSH forward, with
    an on-page reminder); everyone else only sees a non-loopback URL, so public
    visitors never get a dead link to their own machine.
    """
    if user is not None and user.role == "admin":
        return url
    return public_dagster_url(url)


def nav_key(path: str) -> str:
    """Which header nav item is current for this path ("" = none).

    Derived server-side so every page under a section highlights its nav item
    without per-template bookkeeping. Sub-paths (e.g. /console/results/<id>,
    /console/fhir/Observation/<id>) are matched before the generic /console
    catch-all so those pages still light up their parent nav item.
    """
    if path.startswith("/console/simulator"):
        return "simulator"
    if path.startswith("/console/upload"):
        return "upload"
    if path.startswith("/console/findings"):
        return "findings"
    if path.startswith("/console/results"):
        return "results"
    if path.startswith("/console/fhir"):
        return "fhir"
    if path.startswith("/console/messages"):
        return "messages"
    if path.startswith("/console/health"):
        return "health"
    if path.startswith("/console/runs"):
        return "runs"
    if path.startswith("/admin/users"):
        return "users"
    if path.startswith("/console"):
        return "console"
    return ""


def current_user(request: Request) -> AppUser | None:
    return getattr(request.state, "user", None)


def login_redirect(request: Request) -> Response:
    """Send an anonymous caller to sign-in.

    htmx requests get 401 with HX-Redirect instead of a 303: htmx does not swap
    error responses by default, so a full login page can never land inside a
    fragment slot, and the header asks the browser to navigate to sign-in.
    """
    if request.headers.get("HX-Request") == "true":
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    return RedirectResponse("/login", status_code=303)


def require_user(request: Request) -> AppUser:
    user = current_user(request)
    if user is None:
        raise SignInRequired
    return user


def require_role(request: Request, minimum: str) -> AppUser:
    user = require_user(request)
    try:
        _require_role(user, minimum)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return user


def _secure(request: Request) -> bool:
    return request.url.scheme == "https"


def set_session_cookie(request: Request, response: Response, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=SESSION_MAX_AGE,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def render(request: Request, name: str, *, status_code: int = 200, **context: object) -> Response:
    templates: Jinja2Templates = request.app.state.templates
    token = request.cookies.get(CSRF_COOKIE) or new_csrf_token()
    user = current_user(request)
    raw_dagster = str(getattr(request.app.state, "dagster_ui_url", ""))
    shown_dagster = dagster_link(raw_dagster, user)
    payload = {
        "user": user,
        "csrf": token,
        "oidc_providers": getattr(request.app.state, "oidc_providers", []),
        "dagster_ui_url": shown_dagster,
        "dagster_is_loopback": bool(shown_dagster) and is_loopback_url(shown_dagster),
        "active_nav": nav_key(request.url.path),
        **context,
    }
    response = templates.TemplateResponse(request, name, payload, status_code=status_code)
    response.set_cookie(
        CSRF_COOKIE,
        token,
        httponly=True,
        samesite="lax",
        secure=_secure(request),
        path="/",
    )
    return response


def session_factory(request: Request) -> sessionmaker[Session]:
    """The app's session factory, built on first use and cached.

    Construction stays credential-free so the app can be created (and /healthz
    served) without a database; the first request that needs one builds it.
    """
    factory = getattr(request.app.state, "session_factory", None)
    if factory is None:
        factory = build_session_factory(build_engine())
        request.app.state.session_factory = factory
    return factory
