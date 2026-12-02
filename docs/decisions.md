# Design decisions and conventions

Recorded 2026-12-02, before implementation, so reviewers can see the reasoning rather than infer it.

## Stack decisions

| Area | Choice | Reason |
|---|---|---|
| Architecture | Modular monolith; medallion data layers (raw → stg → core → fhir); 12-factor config | One deployable unit suits a single 8 GB lab VM; layers give lineage without distributed-systems overhead |
| Web/API | FastAPI + SQLAlchemy 2 + Alembic + psycopg 3, managed by uv | Typed, locked, migration-driven; proven combination |
| Auth | fastapi-users with httpx-oauth (Google, Microsoft, GitHub); argon2id hashing; server-side sessions | A maintained framework instead of hand-rolled auth; fits the RAM budget where a separate IdP would not |
| Orchestration & visibility | Dagster (assets, run dashboard, live logs, parameterised runs) | Pipeline observability from a leading data-engineering tool rather than bespoke dashboard code |
| Web UI | Jinja2 + htmx served by FastAPI | Server-rendered, testable with TestClient, no Node build chain |
| Quality gates | pytest + ruff + pyright + pre-commit, all enforced in CI | Type and lint errors are caught before review, not during it |
| Runtime | Docker Compose, every published port bound to 127.0.0.1 | Docker-published ports bypass UFW; the loopback bind is the real control |
| Exposure | Tailscale mesh for private access; Tailscale Funnel for the public HTTPS demo | Public URL at $0 without owning a domain; the origin never binds publicly; Funnel also provides stable OAuth redirect URIs |

## Naming

- Import package: `hios`. VM user: `hios`. Database: `hios` (tests use an isolated `hios_test`).
- VM fleet: `hios-u2604-a01` … `a99`, then `b01` … — the provision script picks the next free name.
- SSH: ed25519 keys generated per VM. Tailscale join uses a prompted single-use, 1-day, non-ephemeral auth key.

## Engineering conventions

- Dependencies are locked (`uv sync --locked` in CI); every dependency change ships with its lockfile.
- Alembic migrations are the only schema source of truth; tests build a disposable database from migrations, never `create_all`, and never touch the real one.
- Writes are idempotent at every boundary (unique constraints + conflict handling); callers own transactions.
- Lab values are `Decimal`, never float; timestamps are stored tz-aware in UTC.
- Controlled vocabularies are normalised exactly once, at the ingest edge.
- Enums are VARCHAR + CHECK so vocabularies evolve without `ALTER TYPE`.
- Secrets live only in `.env` (gitignored); `.env.example` carries empty placeholders; real cloud-init seeds and provisioning logs stay local.
- CI runs with least privilege (`contents: read`; only the tag-release job writes) and an ephemeral, randomly-credentialed Postgres.
- Commits are conventional (`feat/fix/test/chore/docs(scope): …`), one coherent change per commit, with the full staged set verified before committing.
- Repository prose is written for the reader cloning the repo: plain, calm, and specific.

## Data honesty

- Synthetic data everywhere, labelled as such on every data-facing surface.
- The synthetic generator uses per-analyte reference ranges and derives abnormal flags from value-versus-range, so demo data is internally consistent.
- FHIR projections declare an AU Core-inspired subset (R4B), not AU Core conformance (R4).
