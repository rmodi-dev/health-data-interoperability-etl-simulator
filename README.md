# Health Data Interoperability & ETL Simulator

[![CI/CD](https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/actions/workflows/ci-cd.yml)
[![Release](https://img.shields.io/github/v/release/rmodi-dev/health-data-interoperability-etl-simulator)](https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/releases/latest)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](pyproject.toml)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)
![Synthetic data only](https://img.shields.io/badge/data-synthetic_only-informational)

A lab-results interoperability pipeline built end to end: HL7 v2.5.1 ORU^R01 over MLLP and ASTM E1381/E1394 (CLSI LIS2-A2) instrument messages land immutably, are normalised and quality-gated, curated into PostgreSQL, and served as a FHIR R4B read API alongside an authenticated web console. Orchestration, run visibility, monitoring, a golden replay and a backup/restore drill are part of the system, not afterthoughts.

**All data is synthetic.** No real patient data or PHI exists anywhere in this repository or its runtime. The FHIR output is an AU Core-inspired subset of R4B (4.3.0) and is **not** an AU Core conformance claim. The ASTM parser implements a **declared E1394 subset**, not a conformance claim; its boundaries are documented in `src/hios/ingest/astm.py`. This is portfolio work, not production experience.

## What is verified

Claims here are backed by a test or a captured artifact — never by assertion.

| Capability | Evidence |
| --- | --- |
| MLLP framing, parsing, idempotent landing and replay | integration suite against real PostgreSQL |
| ASTM E1381 checksum framing and the declared E1394 subset | unit suite plus integration over real TCP |
| Nine DAMA-tagged quality rules; quarantine rather than drop | integration suite |
| Idempotent promotion and FHIR R4B projection, validated against `fhir.resources` R4B | unit and integration suites |
| Protocol detected from the file, with downloadable golden samples | integration suite; refusal and timeout paths reported to the operator |
| One-command golden replay across both protocols | `make replay`: six cases, expected DQA rules and FHIR outcomes asserted, idempotent on re-run |
| Dagster orchestration with live run progress and log tail | console gate; the run panel stops polling at a terminal state |
| Operator tools degrade visibly, never into a dead tab | unit and integration suites; a down tool shows a badge and a dismissible alert |
| Authenticated FHIR read API, audited, reached from off-tailnet | exposure gate |
| A backup restored a destroyed volume with identical row counts | drill transcript |
| A fresh clone reproduces the suite; the wheel ships its templates and golden corpus | clean-clone transcript; `make dist-check` |

At `v0.1.0` the suite stood at **347 tests** (226 unit, 121 integration). After the hardening series — FHIR schema correctness, parser hardening, DQA depth, ASTM parity, the golden replay, console degradation and the coverage close-out — the suite stands at **496 tests**, green on Windows, on the lab VM and in CI. CI also builds the runtime image and checks the Python inside it against `requires-python`. Per-stage commits, runs and artifacts are in the evidence ledger.

## Data flow

Both listeners are event-driven and stay outside Dagster; Dagster owns the batch chain and its run visibility.

```mermaid
flowchart TD
  feed["Synthetic feed or uploaded instrument file"] -->|MLLP 2575| raw[("raw.ingest_message<br/>immutable landing, idempotent")]
  feed -->|E1381 2576| raw
  raw --> stg[("stg.lab_result<br/>normalised observations")]
  subgraph chain["Dagster batch chain — refresh_pipeline"]
    direction TB
    gate{"DQA gate<br/>nine DAMA-tagged rules"}
    core[("core schema<br/>patient, order, specimen, result")]
    proj[("fhir.resource<br/>R4B 4.3.0 projection")]
    gate -->|pass or warning| core
    core --> proj
  end
  stg --> gate
  gate -->|any error| quar[("dq.finding<br/>quarantined, never dropped")]
  proj --> api["FHIR read API<br/>/fhir/*"]
  core --> console["Console<br/>results, lineage, findings"]
  api --> reader["Authenticated reviewer"]
  console --> reader
```

Schemas are `raw`, `stg`, `core`, `dq`, `fhir` and `auth`, created by Alembic migrations rather than `create_all`. Result values are `Numeric`, never float: the exact decimal lives in `core`, and the FHIR payload's decimal literal comes from a serialisation-only conversion. Vocabulary, value and timestamp normalisation happen once, in `hios.ingest.normalise`, so neither wire parser depends on the other.

## Trust boundary

Every published port binds to loopback. The application is the only door, and it checks the session before anything else — including the operator tools, which have no authentication of their own.

```mermaid
flowchart LR
  net["Public internet"] -->|HTTPS| funnel["Tailscale Funnel"]
  tail["Tailnet device"] -->|HTTPS| serve["Tailscale Serve"]
  funnel --> app["FastAPI on 127.0.0.1:8000<br/>session and role gate"]
  serve --> app
  app --> pg[("PostgreSQL<br/>127.0.0.1:5432")]
  mllp["MLLP listener<br/>127.0.0.1:2575"] --> pg
  astm["ASTM listener<br/>127.0.0.1:2576"] --> pg
  app -->|operator or admin| dg["Dagster<br/>127.0.0.1:3000/dagster"]
  app -->|admin| prom["Prometheus<br/>127.0.0.1:9090/prometheus"]
```

## Roles

| Role | Console | FHIR API | Dagster | Prometheus |
| --- | --- | --- | --- | --- |
| viewer | read | read | — | — |
| operator | read and write actions | read | yes | — |
| admin | everything | read | yes | yes |

Dagster's GraphQL API is read-write, so exposing it to viewers would make the read-only role a fiction. Both tools are served same-origin through a session- and role-gated proxy, and every proxied request is audited. Health rows are scoped to the tools each role can open. See ADR 0006.

## Quick start

Unit tests need nothing but Python and uv:

```bash
git clone https://github.com/rmodi-dev/health-data-interoperability-etl-simulator.git
cd health-data-interoperability-etl-simulator
uv sync
uv run pytest -q          # integration tests skip without a database
uv run ruff check .
uv run pyright
```

To run the whole stack on a Linux host with Docker:

```bash
make env                  # generates .env with random secrets, once
make db-up                # PostgreSQL, loopback-only, waits for health
make db-migrate           # Alembic to head
make up                   # mllp, astm, api and monitoring
uv run python -m hios.auth bootstrap-admin
```

Open `http://127.0.0.1:8000`, sign in, and send a synthetic batch from the simulator page, or upload an instrument file — the upload page offers downloadable samples and detects the protocol from the first record. For orchestration, run `make dagster-up` in a second terminal; the console links to it once it is up.

To replay the committed golden corpus against the running database and verify the expected DQA and FHIR outcomes:

```bash
make replay               # six cases; exits non-zero on any mismatch; safe to re-run
```

## Security posture

Passwords are argon2id; sessions are server-side opaque tokens with only a SHA-256 stored. Federated sign-in uses Authlib with PKCE and state. Writes are CSRF-protected and credential endpoints are rate-limited. Every security-relevant action appends an audit row naming the account and the client address. Signed-in responses are `no-store`, and signing out propagates across tabs.

Public reach is Tailscale Funnel in front of a loopback-bound API. **Publicly reachable is not publicly readable**: the FHIR API and the operator tools all require a session. See ADR 0005 and SECURITY.md.

## Documentation

Start at the documentation index.

- Architecture · Requirements · Interface design · Design decisions
- DQA rules — the nine rules, severity semantics, quarantine-not-drop
- Runbook — operations, backup drill, troubleshooting, exposure
- Evidence ledger — each stage's commit, CI run and artifact
- Implementation plan · Test strategy
- ADRs: 0001 Application stack · 0002 Orchestration and run visibility · 0003 GUI-first · 0004 Auth and UI libraries · 0005 Authenticated public FHIR · 0006 Proxied operator tools · 0007 R4B schema validation · 0008 Immutable FHIR snapshots
- VM infrastructure · Contributing and local verification

## Licence

MIT — see LICENSE.
