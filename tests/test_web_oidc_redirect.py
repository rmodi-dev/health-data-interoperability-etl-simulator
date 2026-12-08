"""redirect_uri must equal the externally registered callback URL."""

from types import SimpleNamespace

from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from hios.web.app import create_app


class CaptureClient:
    def __init__(self) -> None:
        self.redirect_uri: str | None = None

    async def authorize_redirect(self, request, redirect_uri):
        self.redirect_uri = redirect_uri
        return RedirectResponse("https://provider.example/authorize", status_code=302)


def test_redirect_uri_uses_public_base_url(monkeypatch) -> None:
    monkeypatch.setenv("PUBLIC_BASE_URL", "https://lab.example.ts.net")
    cap = CaptureClient()
    with TestClient(create_app(oauth=SimpleNamespace(google=cap))) as client:
        client.get("/auth/google/login", follow_redirects=False)
    assert cap.redirect_uri == "https://lab.example.ts.net/auth/google/callback"


def test_redirect_uri_falls_back_to_request_base(monkeypatch) -> None:
    # Pin the setting empty so a lab .env with PUBLIC_BASE_URL cannot flip this test.
    monkeypatch.setenv("PUBLIC_BASE_URL", "")
    cap = CaptureClient()
    with TestClient(create_app(oauth=SimpleNamespace(google=cap))) as client:
        client.get("/auth/google/login", follow_redirects=False)
    assert cap.redirect_uri == "http://testserver/auth/google/callback"
