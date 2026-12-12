"""Unit tests: the client address survives Starlette's async and threadpool hops.

No database. These prove the propagation that the audit writer relies on, so a
synchronous endpoint is attributed exactly like an asynchronous one.
"""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from hios.request_context import current_client_ip, reset_client_ip, set_client_ip


def _app() -> FastAPI:
    app = FastAPI()

    @app.middleware("http")
    async def bind(request, call_next):
        token = set_client_ip(request.client.host if request.client else None)
        try:
            return await call_next(request)
        finally:
            reset_client_ip(token)

    @app.get("/sync")
    def sync_endpoint() -> dict[str, str | None]:
        return {"ip": current_client_ip()}

    @app.get("/async")
    async def async_endpoint() -> dict[str, str | None]:
        return {"ip": current_client_ip()}

    return app


def test_sync_endpoint_sees_client_ip() -> None:
    with TestClient(_app()) as client:
        assert client.get("/sync").json()["ip"] == "testclient"


def test_async_endpoint_sees_client_ip() -> None:
    with TestClient(_app()) as client:
        assert client.get("/async").json()["ip"] == "testclient"


def test_context_is_empty_outside_a_request() -> None:
    assert current_client_ip() is None
