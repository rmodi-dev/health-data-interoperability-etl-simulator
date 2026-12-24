"""Read-only health probes for the console: database, MLLP listener, Dagster.

Each probe returns a plain dict so the page and the polling fragment render the
same structure. Failures are reported as degraded status with the underlying
error text, never as invented green checks.
"""

from __future__ import annotations

import socket
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import httpx2
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from hios.db.session import session_scope


def check_database(factory: sessionmaker[Session]) -> dict[str, Any]:
    try:
        with session_scope(factory) as session:
            version = session.execute(text("select version()")).scalar_one()
        return {"name": "database", "ok": True, "detail": str(version).split(" on ")[0]}
    except Exception as exc:  # noqa: BLE001 - a probe reports failure, it does not raise
        return {"name": "database", "ok": False, "detail": str(exc)}


def _check_tcp(name: str, host: str, port: int, timeout: float) -> dict[str, Any]:
    """One TCP reachability probe, shared by every listener check."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
        return {"name": name, "ok": True, "detail": f"accepting connections at {host}:{port}"}
    except OSError as exc:
        return {"name": name, "ok": False, "detail": str(exc)}


def check_mllp(host: str, port: int, timeout: float = 2.0) -> dict[str, Any]:
    return _check_tcp("mllp", host, port, timeout)


def check_astm(host: str, port: int, timeout: float = 2.0) -> dict[str, Any]:
    return _check_tcp("astm", host, port, timeout)


def check_prometheus(url: str, timeout: float = 2.0) -> dict[str, Any]:
    """Probe Prometheus by TCP at its configured upstream host and port."""
    parts = urlsplit(url)
    host = parts.hostname or "127.0.0.1"
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return _check_tcp("prometheus", host, port, timeout)


def parse_graphql_ping(payload: dict[str, Any]) -> dict[str, Any]:
    if (payload.get("data") or {}).get("__typename") == "Query":
        return {"name": "dagster", "ok": True, "detail": "GraphQL endpoint responding"}
    errors = payload.get("errors") or []
    detail = errors[0].get("message", "unexpected response") if errors else "unexpected response"
    return {"name": "dagster", "ok": False, "detail": detail}


def check_dagster(url: str, timeout: float = 3.0) -> dict[str, Any]:
    try:
        with httpx2.Client(timeout=timeout) as client:
            resp = client.post(url, json={"query": "{ __typename }"})
            resp.raise_for_status()
            return parse_graphql_ping(resp.json())
    except Exception as exc:  # noqa: BLE001
        return {"name": "dagster", "ok": False, "detail": str(exc)}


def run_checks(
    factory: sessionmaker[Session],
    *,
    mllp_host: str,
    mllp_port: int,
    astm_host: str,
    astm_port: int,
    dagster_url: str,
    prometheus_url: str,
) -> dict[str, Any]:
    checks = [
        check_database(factory),
        check_mllp(mllp_host, mllp_port),
        check_astm(astm_host, astm_port),
        check_dagster(dagster_url),
        check_prometheus(prometheus_url),
    ]
    return {
        "checks": checks,
        "checked_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "all_ok": all(c["ok"] for c in checks),
    }
