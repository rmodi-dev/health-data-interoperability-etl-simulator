"""Request-scoped context: the client address, available to any layer.

Set once per request by the web middleware and read by the audit writer, so audit
rows carry the client address even when the write happens inside a service function
that never sees a Request. Starlette copies the context into worker threads for
synchronous endpoints, so the value survives that hop; a unit test asserts it.

The value is None outside a request (CLI, background work), which is the honest
answer for those callers.
"""

from __future__ import annotations

from contextvars import ContextVar, Token

_client_ip: ContextVar[str | None] = ContextVar("hios_client_ip", default=None)


def set_client_ip(value: str | None) -> Token[str | None]:
    """Bind the client address for the current request; returns a reset token."""
    return _client_ip.set(value)


def reset_client_ip(token: Token[str | None]) -> None:
    _client_ip.reset(token)


def current_client_ip() -> str | None:
    return _client_ip.get()
