"""FastAPI application factory: static + templates, session middleware, routes."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from hios.auth.oidc import build_oauth
from hios.auth.service import resolve_session
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.web.deps import SESSION_COOKIE, current_user, render, require_role, require_user
from hios.web.routes_auth import router as auth_router
from hios.web.routes_console import router as console_router
from hios.web.routes_oidc import router as oidc_router
from hios.web.settings import WebSettings

WEB_DIR = Path(__file__).resolve().parent


def _tojson_pretty(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, default=str)


def create_app(
    session_factory: sessionmaker[Session] | None = None, oauth: object = None
) -> FastAPI:
    settings = WebSettings()
    app = FastAPI(title="HIOS console", docs_url=None, redoc_url=None)
    app.state.session_factory = session_factory or build_session_factory(build_engine())
    app.state.oauth = oauth if oauth is not None else build_oauth(settings.oauth_clients())
    app.state.templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    app.state.templates.env.filters["tojson_pretty"] = _tojson_pretty
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key.get_secret_value(),
        same_site="lax",
    )
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
    app.include_router(auth_router)
    app.include_router(oidc_router)
    app.include_router(console_router)

    @app.middleware("http")
    async def load_session(request: Request, call_next):
        request.state.user = None
        token = request.cookies.get(SESSION_COOKIE)
        if token:
            factory = request.app.state.session_factory
            if factory is None:
                factory = build_session_factory(build_engine())
                request.app.state.session_factory = factory
            with session_scope(factory) as session:
                request.state.user = resolve_session(session, token)
        return await call_next(request)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/")
    def home(request: Request):
        if current_user(request) is None:
            return RedirectResponse("/login", status_code=303)
        return render(request, "home.html")

    @app.get("/whoami")
    def whoami(request: Request) -> dict[str, str]:
        user = require_user(request)
        return {"email": user.email, "role": user.role}

    @app.get("/admin/ping")
    def admin_ping(request: Request) -> dict[str, bool]:
        require_role(request, "admin")
        return {"ok": True}

    return app
