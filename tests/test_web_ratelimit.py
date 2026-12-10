"""Acceptance tests: credential endpoints rate-limit per route, not globally."""

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from hios.db.session import build_session_factory
from hios.web.app import create_app

pytestmark = pytest.mark.integration


@pytest.fixture
def client(pg_engine) -> Iterator[TestClient]:
    with TestClient(create_app(session_factory=build_session_factory(pg_engine))) as c:
        yield c


def _exhaust_login(client: TestClient) -> list[int]:
    client.get("/login")
    token = client.cookies["hios_csrf"]
    return [
        client.post(
            "/login",
            data={"email": "nobody@example.org", "password": "x", "csrf_token": token},
        ).status_code
        for _ in range(11)
    ]


def test_login_rate_limited_after_ten_attempts(client: TestClient) -> None:
    codes = _exhaust_login(client)
    assert codes[:10] == [401] * 10
    assert codes[10] == 429


def test_register_bucket_independent_of_login(client: TestClient) -> None:
    _exhaust_login(client)
    client.get("/register")
    token = client.cookies["hios_csrf"]
    r = client.post(
        "/register",
        data={"email": "fresh@example.org", "password": "pw-fresh", "csrf_token": token},
        follow_redirects=False,
    )
    assert r.status_code == 303
