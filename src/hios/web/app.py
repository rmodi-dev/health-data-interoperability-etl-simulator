"""FastAPI application factory: static + templates, session middleware, routes."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, sessionmaker

from hios.auth.service import resolve_session
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.web.deps import SESSION_COOKIE, current_user, render, require_role, require_user
from hios.web.routes_auth import router as auth_router

WEB_DIR = Path(__file__).resolve().parent


def create_app(session_factory: sessionmaker[Session] | None = None) -> FastAPI:
    app = FastAPI(title="HIOS console", docs_url=None, redoc_url=None)
    app.state.session_factory = session_factory
    app.state.templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))
    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")
    app.include_router(auth_router)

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
