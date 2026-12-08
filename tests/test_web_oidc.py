"""Acceptance tests: OIDC callback creates a linked account + session (fake provider)."""

from collections.abc import Iterator
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from starlette.responses import RedirectResponse

from hios.db.session import build_session_factory
from hios.web.app import create_app

pytestmark = pytest.mark.integration


class FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeClient:
    def __init__(self, payload, emails=None):
        self._payload = payload
        self._emails = emails or []

    async def authorize_redirect(self, request, redirect_uri):
        return RedirectResponse("https://provider.example/authorize", status_code=302)

    async def authorize_access_token(self, request):
        return {"userinfo": self._payload}

    async def get(self, path, token=None):
        return FakeResponse(self._payload if path == "user" else self._emails)


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    factory = build_session_factory(pg_engine)
    oauth = SimpleNamespace(
        google=FakeClient(
            {"sub": "g-1", "email": "fed@example.org", "email_verified": True, "name": "Fed"}
        ),
        github=FakeClient(
            {"id": 9, "login": "octo", "name": "Octo"},
            emails=[{"email": "octo@example.org", "primary": True, "verified": True}],
        ),
    )
    with TestClient(create_app(session_factory=factory, oauth=oauth)) as c:
        yield c


def test_google_callback_creates_session(client: TestClient) -> None:
    r = client.get("/auth/google/callback", follow_redirects=False)
    assert r.status_code == 303
    assert client.get("/whoami").json()["email"] == "fed@example.org"


def test_github_callback_uses_primary_verified_email(client: TestClient) -> None:
    r = client.get("/auth/github/callback", follow_redirects=False)
    assert r.status_code == 303
    assert client.get("/whoami").json()["email"] == "octo@example.org"


def test_unverified_email_callback_rejected(pg_engine) -> None:
    factory = build_session_factory(pg_engine)
    oauth = SimpleNamespace(
        google=FakeClient({"sub": "g-2", "email": "no@example.org", "email_verified": False})
    )
    with TestClient(create_app(session_factory=factory, oauth=oauth)) as c:
        assert c.get("/auth/google/callback").status_code == 400


def test_default_factory_callback_path(pg_engine, monkeypatch) -> None:
    """Container path: create_app() with no injected factory, anonymous callback."""
    monkeypatch.setenv("POSTGRES_DB", "hios_test")
    oauth = SimpleNamespace(
        google=FakeClient(
            {"sub": "g-def", "email": "deffed@example.org", "email_verified": True, "name": "Def"}
        )
    )
    with TestClient(create_app(oauth=oauth)) as c:
        r = c.get("/auth/google/callback", follow_redirects=False)
        assert r.status_code == 303
        assert c.get("/whoami").json()["email"] == "deffed@example.org"
