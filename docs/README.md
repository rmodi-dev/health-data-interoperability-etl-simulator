# Documentation

Reader-facing documentation for the Health Data Interoperability & ETL Simulator. All data handled by this project is synthetic.

## Index

- [Implementation plan](implementation-plan.md) — stages, gates, definition of done.
- [Design decisions](decisions.md) — stack and conventions at a glance.
- [Requirements](requirements.md) — functional and non-functional baseline, user stories, acceptance.
- [Architecture](architecture.md) — context and containers, components, data flow, trust boundaries.
- [Interface design](interface-design.md) — console page inventory, htmx contracts, FHIR read API.
- [DQA rules](dqa-rules.md) — the nine DAMA-tagged rules, severity semantics, quarantine-not-drop.
- [Test strategy](test-strategy.md) — pyramid, isolation rules, counted predictions, evidence policy.
- [Runbook](runbook.md) — operations, backup and restore, monitoring, troubleshooting, exposure.
- [Evidence ledger](evidence-ledger.md) — each stage's commit, CI run and captured artifact.

## Decision records

- [ADR 0001: Application stack](adr/0001-stack.md)
- [ADR 0002: Orchestration and run visibility](adr/0002-orchestration-visibility.md)
- [ADR 0003: GUI-first product surface](adr/0003-gui-first.md)
- [ADR 0004: Auth and UI libraries](adr/0004-auth-ui-libraries.md) — supersedes the auth clause of 0001
- [ADR 0005: The public FHIR endpoint is authenticated](adr/0005-authenticated-public-fhir.md) — amends FR-11
- [ADR 0006: Dagster and Prometheus are served through a session-gated proxy](adr/0006-proxied-operator-tools.md)
- [ADR 0007: R4B schema validation and a canonical-safe profile URN](docs/adr/0007-r4b-schema-validation.md)
- [ADR 0008: Immutable FHIR snapshots; corrections are new logical resources](docs/adr/0008-immutable-fhir-snapshots.md)

## Captured evidence

- [Backup and restore drill](evidence/stage10-backup-restore.md)
- [Clean clone and wheel verification](evidence/stage11-clean-clone.md)

## Conventions

- One concern per document; decisions are recorded as ADRs with context, decision and consequences.
- Claims about behaviour are backed by a test or a captured artifact. No invented metrics.
- Prose is not hard-wrapped; line flow is left to the reader's window. Fenced blocks keep their natural structure.
- Private study notes live outside this repository, in a gitignored `private/` directory.
