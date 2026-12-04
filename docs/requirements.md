# Requirements

All data handled by this project is **synthetic**. No real patient data, no PHI, anywhere. This document is the acceptance baseline: each requirement names the stage that delivers it and how it is verified.

## Actors

- **Lab operator** — authenticated user of the web console: generates feeds, uploads instrument-result files, replays landed messages, inspects quality findings and lineage.
- **Reviewer** — unauthenticated reader of the public, read-only FHIR demo endpoint.
- **Instrument feed** — the synthetic simulator (or an uploaded file) speaking HL7 v2.5.1 over MLLP.
- **Operator (ops)** — engineer using CLI/Make targets for headless operation and CI.

## Functional requirements

| ID | Requirement | Stage | Verification |
|---|---|---|---|
| FR-01 | Accept ORU^R01 over MLLP; answer AA/AE; a reject never kills the listener | 4 | listener integration tests; ACK assertions |
| FR-02 | Land every inbound message immutably with sha256 and a natural key; replay is a no-op | 4 | idempotence tests; SQL counts after replay |
| FR-03 | Normalise vocabularies once at the ingest edge (status words, LOINC/UCUM systems, SPM-2 specimen) | 4 | parser unit tests; no raw codes downstream |
| FR-04 | Gate staged results with six DAMA-tagged DQA rules; quarantine, never drop; persist findings | 6 | rule unit tests; quarantine refusal tests |
| FR-05 | Promote only passed results into curated core; promotion idempotent; Decimal values, UTC timestamps | 6 | promotion tests; `alembic check` |
| FR-06 | Project curated results to FHIR R4B (Patient, Specimen, Observation, DiagnosticReport); declare an AU Core-inspired subset, not conformance | 6 | projection tests; profile declaration asserted |
| FR-07 | Parameterised synthetic feed: count, seed, malformed ratio; per-analyte ranges; flags derived from value-vs-range; malformed kinds labelled | 4 | determinism tests; kind behaviour tests |
| FR-08 | Web console (primary GUI): feed controls, upload, replay, live run progress, DQA explorer, per-result lineage, FHIR browse | 8 | page acceptance tests via TestClient |
| FR-09 | Register/login plus Google/Microsoft/GitHub OIDC; roles admin/operator/viewer; audit log of user actions | 8 | auth flow tests; SSO redirect tests |
| FR-10 | Dagster assets/jobs/schedules for the pipeline; run logs and asset lineage visible | 7 | triggered + scheduled run gates |
| FR-11 | Public read-only FHIR API over Tailscale Funnel; no public write surface | 9 | mobile-network HTTPS gate |
| FR-12 | Backup/restore drill and optional monitoring profile, documented in a runbook | 10 | drill transcript |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-01 | Synthetic-only data, labelled on every data-facing surface |
| NFR-02 | Every published port binds 127.0.0.1; Docker-published ports bypass ufw, so the bind is the control |
| NFR-03 | Idempotency at every write boundary (unique constraints + conflict handling); callers own transactions |
| NFR-04 | Lab values are Decimal, never float; timestamps stored tz-aware UTC |
| NFR-05 | Zero budget: local Hyper-V/Docker, free tiers, open-source tooling |
| NFR-06 | Fits an 8 GB VM: Postgres 512 MB, API ~256 MB, MLLP ~128 MB, Dagster ~0.7-1 GB, OS headroom |
| NFR-07 | Three-machine gate: Windows unit suite, VM full suite, CI; counted predictions, observed run numbers |
| NFR-08 | No benchmark, uptime or throughput claim without a captured artifact |
| NFR-09 | GUI-first (ADR 0003); CLI/Make are secondary ops entry points and remain tested |
| NFR-10 | Secrets only in `.env` and local seed material; both gitignored; CI uses ephemeral random credentials |

## User stories (console, GUI-first)

- As an operator, I can generate a synthetic batch with chosen count/seed/malformed ratio from a form, so that I can reproduce a scenario without a terminal. **Accept:** form posts a Dagster run; progress renders without page reload; result counts match the run summary.
- As an operator, I can upload an HL7 file of instrument results and see it land, stage and gate. **Accept:** upload acceptance test; findings visible for malformed rows.
- As an operator, I can replay a landed message and see that counts do not grow. **Accept:** replay acceptance test asserting idempotence.
- As an operator, I can open a result and see its lineage raw → stg → core → fhir with the DQA verdict. **Accept:** lineage page test per layer.
- As a reviewer, I can read the public FHIR endpoint from a mobile network without credentials. **Accept:** HTTPS gate from outside the tailnet.

## Out of scope

Real PHI; AU Core conformance claims; inbound message types beyond ORU^R01 (other channels reserved); multi-tenancy; production high availability; paid cloud infrastructure.
