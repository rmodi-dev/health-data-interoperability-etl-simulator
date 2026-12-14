"""FastAPI application factory: static + templates, session middleware, routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from hios.auth.oidc import PROVIDER_LABELS, build_oauth
from hios.auth.service import resolve_session
from hios.db.session import session_scope
from hios.request_context import reset_client_ip, set_client_ip
from hios.web.deps import (
    SESSION_COOKIE,
    SignInRequired,
    current_user,
    login_redirect,
    require_role,
    require_user,
)
from hios.web.deps import session_factory as get_session_factory
from hios.web.ratelimit import RateLimiter
from hios.web.routes_admin import router as admin_router
from hios.web.routes_auth import router as auth_router
from hios.web.routes_console import router as console_router
from hios.web.routes_fhir import router as fhir_router
from hios.web.routes_messages import router as messages_router
from hios.web.routes_oidc import router as oidc_router
from hios.web.routes_ops import router as ops_router
from hios.web.routes_proxy import router as proxy_router
from hios.web.routes_upload import router as upload_router
from hios.web.settings import WebSettings

WEB_DIR = Path(__file__).resolve().parent

# Endpoints that answer with JSON rather than HTML: an anonymous call gets a JSON
# 401, not a redirect. Everything else is a browser surface and is sent to sign-in.
API_JSON_PATHS = frozenset({"/whoami", "/admin/ping"})


def create_app(
    session_factory: sessionmaker[Session] | None = None, oauth: object = None
) -> FastAPI:
    settings = WebSettings()
    app = FastAPI(title="HIOS console", docs_url=None, redoc_url=None)
    # May be None: construction must not require DB credentials. The first request
    # that needs a session builds and caches the factory via deps.session_factory.
    app.state.session_factory = session_factory
    app.state.rate_limiter = RateLimiter()
    app.state.public_base_url = settings.public_base_url
    app.state.oauth = (
        oauth
        if oauth is not None
        else build_oauth(settings.oauth_clients(), microsoft_tenant=settings.microsoft_tenant_id)
    )
    app.state.oidc_providers = [
        {"name": name, "label": PROVIDER_LABELS[name]}
        for name in ("google", "microsoft", "github")
        if getattr(app.state.oauth, name, None) is not None
    ]
    app.state.dagster_ui_url = settings.dagster_ui_url
    app.state.templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key.get_secret_value(),
        same_site="lax",
    )
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
    app.include_router(auth_router)
    app.include_router(oidc_router)
    app.include_router(console_router)
    app.include_router(ops_router)
    app.include_router(upload_router)
    app.include_router(messages_router)
    app.include_router(fhir_router)
    app.include_router(admin_router)
    app.include_router(proxy_router)

    @app.exception_handler(SignInRequired)
    async def sign_in_required(request: Request, exc: SignInRequired):
        """One place decides how an anonymous caller is told to sign in.

        Form posts navigate, htmx requests get a client-side redirect header, and
        JSON endpoints keep their machine-readable 401.
        """
        if request.url.path in API_JSON_PATHS:
            return JSONResponse({"detail": "sign in required"}, status_code=401)
        return login_redirect(request)

    @app.middleware("http")
    async def load_session(request: Request, call_next):
        # Bind the client address before call_next so every downstream audit write
        # is attributed, including writes inside synchronous endpoints.
        token = set_client_ip(request.client.host if request.client else None)
        try:
            request.state.user = None
            cookie = request.cookies.get(SESSION_COOKIE)
            if cookie:
                with session_scope(get_session_factory(request)) as session:
                    request.state.user = resolve_session(session, cookie)
            return await call_next(request)
        finally:
            reset_client_ip(token)

    @app.middleware("http")
    async def no_store(request: Request, call_next):
        # Signed-in pages and API payloads must not be replayed from a cache after
        # sign-out. Static assets stay cacheable. Browsers that still restore such
        # a page from bfcache are handled by the pageshow guard in base.html.
        response = await call_next(request)
        if not request.url.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def home(request: Request):
        """Pure router: signed-in lands on the dashboard, anonymous on login.

        There is no separate Home page — the header nav already lists every
        destination with role gating, so a bullet list of links would be redundant.
        """
        if current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        return RedirectResponse("/console", status_code=303)

    @app.get("/whoami")
    def whoami(request: Request) -> dict[str, str]:
        user = require_user(request)
        return {"email": user.email, "role": user.role}

    @app.get("/admin/ping")
    def admin_ping(request: Request) -> dict[str, bool]:
        require_role(request, "admin")
        return {"ok": True}

    return app
