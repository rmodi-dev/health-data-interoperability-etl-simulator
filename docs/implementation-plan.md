# Implementation plan

Stages are delivered as small coupled commits, each with an explicit gate: Windows unit suite, VM full suite, CI, and a manual gate where runtime behaviour is involved. No stage opens while CI is red.

## Provenance and delivery history

This repository is a rebuild of a proven predecessor project. The commit history preserves the order in which the rebuild actually happened: the platform and ingest pipeline were re-proven first, and this design baseline was formalised once those platform gates were green. The stage order below is the recommended order for reproducing the project from scratch; it is not a claim about commit order.

## Definition of done (per stage)

- Tests counted and predicted before delivery; observed counts recorded.
- Windows: ruff format/check, pyright, pytest green.
- VM: full suite green against real Postgres; runtime gates exercised where applicable.
- CI green on the pushed commit; run number observed, never predicted.
- Documentation and evidence updated in the same commit as the behaviour they describe.
- When a commit changes `src/`, the VM gate rebuilds the container (`make web-up`); the api runs a copied snapshot, not the working tree.

## Stages

| Stage | Scope | Gate highlights |
|---|---|---|
| 0 | Analysis & design baseline: requirements, architecture, interface design, plan, ADRs, test strategy, runbook | docs review; every cross-reference resolves; private notes excluded |
| 1 | Scaffold, hygiene, dormant CI | local commit; suite green |
| 2 | VM provisioning (seed, Hyper-V, mgmt NIC, seed cleanup) | bring-up transcript; platform gate |
| 3 | Postgres in Compose; Makefile DB targets | db-up/shell/clean on VM |
| 4 | Declarative medallion models; Alembic 0001 | migrate + check + history on VM |
| 5 | MLLP framing, parser, listener, simulator | feed replay idempotence; counts |
| 6 | DQA gate, curate/promote, FHIR R4B projection | quarantine refusal; promotion idempotence |
| 7 | Dagster orchestration and run visibility | scheduled + triggered runs; logs |
| 8 | Auth + SSO + web console (primary GUI) | register/login/SSO flows; page acceptance tests |
| 9 | Public FHIR read API + Funnel demo | authenticated HTTPS read from a mobile network |
| 10 | Ops: backup/restore drill, monitoring | drill transcript; monitoring profile opt-in |
| 11 | Packaging (incl. Dagster dg-project migration), evidence ledger, fresh clone | clean-clone suite |
| 12 | Documentation review, then release tag | reviewer-facing docs and comments; tag on the reviewed tree |

## Interface policy

GUI-first (ADR 0003). The console is the product surface; CLI/Make are secondary ops entry points and remain tested.

## Honesty policy

Synthetic data everywhere, labelled as such. No benchmark, uptime or throughput claim without a captured artifact. Known defects documented with cause and fix status.

## Documentation review (Stage 12)

The repository is read by someone evaluating the work, not by the person who built it. Before tagging, every document, docstring and comment is reviewed against that reader:

- Tone addresses the operator or reviewer. Build-history narration, stage bookkeeping and self-referential instructions are removed or moved into the evidence ledger.
- Markdown prose is not hard-wrapped; line flow is left to the reader's window. Fenced blocks keep their natural structure.
- Every cross-reference resolves, and every claim in the README is backed by a captured artifact or a test.
- Docstrings and comments explain why a choice was made, not what the next build step is.
- Private notes stay outside the repository.

The release tag is cut only after this review, so the tagged tree is the reviewed one.

## Deferred additions (after the initial plan)

- Authenticated reverse proxy for the Dagster UI (console-session-gated, websocket-aware), replacing the SSH-forward workaround for remote deep-UI access. Approved in principle 2026-12-08; to be scheduled after Stage 12.

## Amendments

- **FR-11 (amended 2026-12-12, ADR 0005).** The original row reads "Public read-only FHIR API over Tailscale Funnel; no public write surface", verified from a mobile network. Access is now **authenticated**: `/fhir/*` is publicly reachable over Funnel but requires a console session (viewer+), returns `401` with an OperationOutcome to anonymous callers, and audits every read and search. The mobile-network gate is satisfied by signing in from off-tailnet and then reading the endpoint. No write surface exists. See `docs/adr/0005-authenticated-public-fhir.md`.
- **Stage 11/12 split (2026-12-12).** The release tag moves from Stage 11 to Stage 12 so it follows the documentation review rather than preceding it. Stage 11 retains packaging, the evidence ledger and the fresh-clone suite.
