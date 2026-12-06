"""Unit tests for OIDC redirect wiring (fake client, no DB, no network)."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from hios.web.app import create_app


class FakeClient:
    async def authorize_redirect(self, request, redirect_uri):
        return RedirectResponse("https://provider.example/authorize", status_code=302)


def test_oidc_login_redirects_to_provider() -> None:
    app = create_app(oauth=SimpleNamespace(google=FakeClient()))
    with TestClient(app) as client:
        r = client.get("/auth/google/login", follow_redirects=False)
        assert r.status_code == 302
        assert r.headers["location"].startswith("https://provider.example/")


def test_oidc_unconfigured_provider_404() -> None:
    with TestClient(create_app(oauth=SimpleNamespace())) as client:
        assert client.get("/auth/nope/login").status_code == 404
