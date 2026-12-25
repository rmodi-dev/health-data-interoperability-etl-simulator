"""Session-gated reverse proxy for the Dagster UI and Prometheus (ADR 0006).

Neither upstream authenticates. Funnel publishes the whole port, so the session
and role check here is the only access control: without it, proxying would expose
run launch/terminate and internal metrics to the internet.

Paths are forwarded unchanged. Dagster runs with --path-prefix /dagster and
Prometheus with --web.route-prefix=/prometheus, so each generates its own prefixed
URLs and no URL rewriting is needed. Their HTML carries no console chrome, so the
sign-out listener is injected: a proxied tab must reload when the session ends in
another tab. Upstreams must be loopback; a remote target is refused.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import re
from typing import Any

import httpx2
import websockets
from fastapi import APIRouter, Request, Response, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool

from hios.auth.service import record_audit, resolve_session
from hios.db.session import build_engine, build_session_factory, session_scope
from hios.web.deps import (
    SESSION_COOKIE,
    TOOL_LABELS,
    TOOL_REMEDY,
    is_loopback_url,
    render,
    require_role,
    session_factory,
)
from hios.web.settings import WebSettings

log = logging.getLogger(__name__)

router = APIRouter()

DAGSTER_PREFIX = "/dagster"
PROMETHEUS_PREFIX = "/prometheus"
SESSION_RECHECK_SECONDS = 15
TOOL_ROLES = ("operator", "admin")

# Base64/hex only: the nonce is echoed into an attribute, so quotes, angle
# brackets and whitespace must never survive the match.
_NONCE = re.compile(r"nonce-([A-Za-z0-9+/=_-]+)")

# Hop-by-hop and recomputed headers never cross the proxy in either direction.
_DROP_RESPONSE = frozenset(
    {
        "connection",
        "keep-alive",
        "transfer-encoding",
        "content-encoding",
        "content-length",
        "set-cookie",
        "upgrade",
    }
)
_FORWARD_REQUEST = ("accept", "accept-language", "content-type", "user-agent")


def _upstream(base: str) -> str:
    if not is_loopback_url(base):
        raise RuntimeError(f"proxy upstream must be loopback, got {base!r}")
    return base.rstrip("/")


def _with_signout_listener(body: bytes, content_type: str, csp: str = "") -> bytes:
    """Add the console's sign-out listener to proxied HTML.

    Without it a tool tab keeps rendering after sign-out, because it has no
    console chrome and therefore no storage listener. Dagster's CSP uses
    'strict-dynamic', which ignores host allowlists: the injected script runs only
    with the upstream nonce, so it is read from the policy header and applied.
    Non-HTML passes through untouched, and HTML without a </head> is left alone
    rather than mangled.
    """
    if "text/html" not in content_type.lower():
        return body
    index = body.lower().find(b"</head>")
    if index < 0:
        return body
    match = _NONCE.search(csp)
    nonce = f' nonce="{match.group(1)}"' if match else ""
    tag = f'<script src="/static/session.js" defer{nonce}></script>'.encode()
    return body[:index] + tag + body[index:]


def _send(method: str, url: str, body: bytes, headers: dict[str, str]) -> Any:
    """One place performs the upstream call, so tests can replace it."""
    with httpx2.Client(timeout=30.0) as client:
        return client.request(method, url, content=body, headers=headers, follow_redirects=False)


async def _forward(request: Request, base: str, minimum: str, key: str) -> Response:
    user = require_role(request, minimum)
    target = _upstream(base)
    body = await request.body()
    headers = {name: request.headers[name] for name in _FORWARD_REQUEST if name in request.headers}
    url = target + request.url.path
    if request.url.query:
        url += "?" + request.url.query
    try:
        upstream = await run_in_threadpool(_send, request.method, url, body, headers)
    except Exception as exc:  # noqa: BLE001 - a dead upstream is a 502, not a traceback
        # A race between the nav probe and the click can still land here. Give the
        # operator console chrome, the remedy and a way back, not bare text.
        return render(
            request,
            "console/tool_unreachable.html",
            status_code=502,
            label=TOOL_LABELS[key],
            remedy=TOOL_REMEDY[key],
            detail=str(exc),
        )
    out = {k: v for k, v in upstream.headers.items() if k.lower() not in _DROP_RESPONSE}
    location = out.get("location")
    if location and location.startswith(target):
        out["location"] = location[len(target) :] or "/"
    content_type = upstream.headers.get("content-type", "")
    payload = _with_signout_listener(
        upstream.content, content_type, upstream.headers.get("content-security-policy", "")
    )
    with session_scope(session_factory(request)) as session:
        record_audit(session, user.id, "tool_proxy", f"{request.method} {request.url.path}")
    return Response(
        content=payload,
        status_code=upstream.status_code,
        headers=out,
        media_type=content_type or None,
    )


@router.api_route(
    DAGSTER_PREFIX + "/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
)
async def dagster_http(request: Request, path: str) -> Response:
    return await _forward(request, WebSettings().dagster_upstream_url, "operator", "dagster")


@router.api_route(
    PROMETHEUS_PREFIX + "/{path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"],
)
async def prometheus_http(request: Request, path: str) -> Response:
    return await _forward(request, WebSettings().prometheus_upstream_url, "admin", "prometheus")


async def _pump_client(client: WebSocket, upstream: Any) -> None:
    while True:
        message = await client.receive()
        if message["type"] == "websocket.disconnect":
            await upstream.close()
            return
        if message.get("text") is not None:
            await upstream.send(message["text"])
        elif message.get("bytes") is not None:
            await upstream.send(message["bytes"])


async def _pump_upstream(client: WebSocket, upstream: Any) -> None:
    async for message in upstream:
        if isinstance(message, bytes):
            await client.send_bytes(message)
        else:
            await client.send_text(message)


async def _watch_session(client: WebSocket, upstream: Any, token: str) -> None:
    """Close the relay when the console session ends while the socket is open.

    Authenticating only at connect time would let a signed-out tab keep streaming
    live run logs. A session that cannot be verified is treated as ended, so a
    database hiccup closes the relay rather than leaving it open unauthenticated.
    """
    factory = build_session_factory(build_engine())
    while True:
        await asyncio.sleep(SESSION_RECHECK_SECONDS)
        try:
            with session_scope(factory) as session:
                user = resolve_session(session, token)
        except Exception as exc:  # noqa: BLE001 - unverifiable means closed
            log.warning("subscription session check failed: %s", exc)
            user = None
        if user is None or user.role not in TOOL_ROLES:
            with contextlib.suppress(Exception):
                await client.close(code=1008)
            with contextlib.suppress(Exception):
                await upstream.close()
            return


@router.websocket(DAGSTER_PREFIX + "/graphql")
async def dagster_subscriptions(client: WebSocket) -> None:
    """Relay Dagster's GraphQL subscriptions, gated on the console session.

    The HTTP session middleware does not run for websocket scope, so the session
    is resolved here from the cookie before the connection is accepted.
    """
    token = client.cookies.get(SESSION_COOKIE)
    user = None
    if token:
        factory = build_session_factory(build_engine())
        with session_scope(factory) as session:
            user = resolve_session(session, token)
    if user is None or user.role not in TOOL_ROLES or token is None:
        await client.close(code=1008)
        return
    requested = client.headers.get("sec-websocket-protocol", "")
    # Client-supplied names pass through to the library, which validates them.
    # list[Any] keeps that passthrough honest: Subprotocol is a NewType over str.
    protocols: list[Any] = [p.strip() for p in requested.split(",") if p.strip()]
    target = _upstream(WebSettings().dagster_upstream_url).replace("http", "ws", 1)
    await client.accept(subprotocol=protocols[0] if protocols else None)
    try:
        async with websockets.connect(
            target + DAGSTER_PREFIX + "/graphql",
            subprotocols=protocols or None,
            open_timeout=10,
        ) as upstream:
            done, pending = await asyncio.wait(
                [
                    asyncio.create_task(_pump_client(client, upstream)),
                    asyncio.create_task(_pump_upstream(client, upstream)),
                    asyncio.create_task(_watch_session(client, upstream, token)),
                ],
                return_when=asyncio.FIRST_COMPLETED,
            )
            for task in pending:
                task.cancel()
            # asyncio.wait stores exceptions instead of raising them; a task that
            # died silently must still end the relay, not leave it streaming.
            for task in done:
                exc = task.exception()
                if exc is not None:
                    log.warning("subscription relay task failed: %s", exc)
    except (WebSocketDisconnect, OSError, websockets.WebSocketException):
        pass
    finally:
        with contextlib.suppress(Exception):
            await client.close()
