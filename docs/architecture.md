# Architecture

Style: a modular monolith with medallion data layers (raw → stg → core → fhir) and ports-and-adapters boundaries at the ingest edge. One deployable unit per concern on a single lab VM; no distributed-systems overhead.

## System context

```mermaid
flowchart LR
  operator["Lab operator (browser)"]
  reviewer["Reviewer (public, read-only)"]
  idp["Federated IdPs: Google / Microsoft / GitHub"]
  sim["Synthetic instrument feed"]
  sys["HIOS simulator platform"]
  operator -->|"console: generate, upload, replay, inspect"| sys
  sim -->|"HL7 v2.5.1 over MLLP"| sys
  idp -->|"OIDC code flow"| sys
  sys -->|"FHIR R4B read API via Tailscale Funnel"| reviewer
```

## Containers

```mermaid
flowchart TB
  subgraph vm["Hyper-V VM: Ubuntu 26.04, 8 GB static RAM, 4 vCPU"]
    console["Web console + API (FastAPI + htmx) 127.0.0.1:8000"]
    mllp["MLLP listener 127.0.0.1:2575"]
    dag["Dagster webserver + daemon"]
    pg["PostgreSQL 17: raw / stg / core / dq / fhir, 127.0.0.1:5432"]
  end
  browser["Operator browser"] -->|"tailnet or LAN management IP"| console
  funnel["Tailscale Funnel (public HTTPS)"] -->|"read-only FHIR"| console
  console --> pg
  mllp --> pg
  dag --> pg
  console -->|"trigger runs, read run state"| dag
  feed["Simulator (console job or CLI)"] --> mllp
```

## Components

| Module | Responsibility | Stage |
|---|---|---|
| `hios.ingest.mllp` | MLLP framing codec, MSH parsing, ACK construction | 4 |
| `hios.ingest.hl7` | ORU^R01 tokenizer; owns `StagedResultInput`; single-point vocabulary normalisation | 4 |
| `hios.ingest.server` | asyncio listener; one transaction per message; parse outside the transaction | 4 |
| `hios.db.repository` | Idempotent land/stage (and later promote) via conflict handling + RETURNING | 4/6 |
| `hios.simulator` | Deterministic synthetic feed; per-analyte ranges; derived flags; labelled malformed kinds | 4 |
| `hios.dq` | Six DAMA-tagged rules; quarantine verdicts; findings | 6 |
| `hios.core` | Curate/promote passed results; patient/order/specimen identity | 6 |
| `hios.fhir` | R4B projection; curated words → FHIR status; profile declaration | 6 |
| `hios.pipeline` | Dagster assets/jobs/schedules | 7 |
| `hios.auth` | fastapi-users + OIDC; roles; audit log | 8 |
| `hios.web` | Console pages (htmx); run progress; DQA explorer; lineage; FHIR browse | 8 |
| `hios.api` | REST + FHIR read facade | 9 |

## Data flow

```mermaid
flowchart LR
  a["ORU^R01 frame"] --> b["raw.ingest_message (immutable, sha256, natural key)"]
  b --> c["stg.lab_result (normalised once)"]
  c --> d{"DQA gate: six DAMA rules"}
  d -->|passed| e["core.patient / lab_order / specimen / lab_result"]
  d -->|quarantined| q["dq.finding + stg disposition"]
  e --> f["fhir.resource (R4B projection, versioned)"]
```

## Trust boundaries

- **Browser → console:** tailnet mesh or LAN management IP; session cookie auth; CSRF protection; no public write surface.
- **Funnel → API:** public HTTPS terminates at Tailscale; origin stays loopback-bound; read-only FHIR paths only.
- **IdP → auth:** OIDC code flow with state + PKCE; account linking keyed on verified email.
- **Listener → DB:** loopback-only Postgres; container network internal; credentials from `.env`.
- **Host → VM:** ed25519 SSH; console break-glass password for network failure; seed material local-only and deleted after bootstrap.

## Cross-cutting decisions

- Idempotency: unique natural keys + `ON CONFLICT DO NOTHING` + `RETURNING` (never driver rowcount); callers own transactions; batch runners commit per row.
- Schema: Alembic only; tests build a disposable database from migrations, never `create_all`, never the real one.
- Config: 12-factor; secrets in `.env`/environment; `.env.example` carries empty placeholders.
- Observability: structured logs with run/request ids; Dagster run state is the source of truth for progress.
- Types: Decimal for values; tz-aware UTC; VARCHAR + CHECK over native enums; no ORM lazy relationships.

## Failure modes and behaviour

| Failure | Behaviour |
|---|---|
| Replayed message | Natural-key conflict; existing row returned; counts unchanged |
| Unparseable MSH | ACK AE; nothing landed; listener stays up |
| Parse failure after MSH | Raw landed as `parse_failed`; ACK AE; raw preserved for evidence |
| DQA violation | Staged row quarantined; finding persisted; promotion refused |
| Postgres down | Listener ACKs AE; integration tests skip with explicit reason; console shows degraded state |
| Spent/expired Tailscale key | Bootstrap join non-fatal; manual join documented; platform gate reports state |

## Decision records

- [ADR 0001: Application stack](adr/0001-stack.md)
- [ADR 0002: Orchestration and run visibility](adr/0002-orchestration-visibility.md)
- [ADR 0003: GUI-first product surface](adr/0003-gui-first.md)
- [Stage 0 decisions summary](decisions.md)
