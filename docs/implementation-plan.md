# Implementation plan

Stages are delivered as small coupled commits, each with an explicit gate: Windows unit suite, VM full suite, CI, and a manual gate where runtime behaviour is involved. No stage opens while CI is red.

## Definition of done (per stage)

- Tests counted and predicted before delivery; observed counts recorded.
- Windows: ruff format/check, pyright, pytest green.
- VM: full suite green against real Postgres; runtime gates exercised where applicable.
- CI green on the pushed commit; run number observed, never predicted.
- Documentation and evidence updated in the same commit as the behaviour they describe.

## Stages

| Stage | Scope | Gate highlights |
|---|---|---|
| 0 | Scaffold, hygiene, dormant CI | local commit; suite green |
| 1 | VM provisioning (seed, Hyper-V, mgmt NIC, seed cleanup) | bring-up transcript; platform gate |
| 2 | Postgres in Compose; Makefile DB targets | db-up/shell/clean on VM |
| 3 | Declarative medallion models; Alembic 0001 | migrate + check + history on VM |
| 4 | MLLP framing, parser, listener, simulator | feed replay idempotence; counts |
| 5 | Analysis & design baseline (requirements, architecture, interface design, plan, ADRs, test strategy, runbook) | docs review; private notes excluded |
| 6 | DQA gate, curate/promote, FHIR R4B projection | quarantine refusal; promotion idempotence |
| 7 | Dagster orchestration and run visibility | scheduled + triggered runs; logs |
| 8 | Auth + SSO + web console (primary GUI) | register/login/SSO flows; page acceptance tests |
| 9 | Public FHIR read API + Funnel demo | public HTTPS from mobile network |
| 10 | Ops: backup/restore drill, monitoring | drill transcript |
| 11 | Packaging, evidence ledger, tag, fresh clone | release + clean-clone suite |

## Interface policy

GUI-first (ADR 0003). The console is the product surface; CLI/Make are secondary ops entry points and remain tested.

## Honesty policy

Synthetic data everywhere, labelled as such. No benchmark, uptime or throughput claim without a captured artifact. Known defects documented with cause and fix status.
