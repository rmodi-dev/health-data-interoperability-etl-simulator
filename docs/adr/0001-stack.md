# ADR 0001: Application stack

- Status: accepted
- Date: 2026-12-04

## Context

The project must run on a single 8 GB lab VM at zero cost, be reproducible by a cloner, and keep type/lint/test failures out of review. Prior art in the legacy repository proved a Python stack end to end; the rebuild keeps what was proven and names it explicitly.

## Decision

- Language/runtime: Python 3.12, managed by uv with a committed lockfile (`uv sync --locked` in CI).
- Web/API: FastAPI + Starlette; server-rendered UI with Jinja2 + htmx (no Node build chain).
- Persistence: PostgreSQL 17 via SQLAlchemy 2.0 (psycopg 3); Alembic migrations are the only schema source of truth.
- Auth: fastapi-users with httpx-oauth for Google/Microsoft/GitHub OIDC; argon2id password hashing; server-side sessions.
- Quality gates: ruff (format + lint), pyright, pytest, pre-commit; all enforced in CI.

## Consequences

- One deployable unit per concern; no distributed-systems overhead on the lab VM.
- htmx keeps console pages testable with FastAPI's TestClient.
- Dependency changes always ship with their lockfile; version pins are verified, never assumed.
