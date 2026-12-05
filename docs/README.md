# Documentation

Reader-facing documentation for the Health Data Interoperability & ETL Simulator. All data handled by this project is synthetic.

## Index

- [Implementation plan](implementation-plan.md) — stages, gates, definition of done.
- [Design decisions (Stage 0 summary)](decisions.md) — stack and conventions at a glance.
- [Requirements](requirements.md) — functional/non-functional baseline, user stories, acceptance.
- [Architecture](architecture.md) — C4-style context/containers, components, data flow, trust boundaries.
- [ADR 0001: Application stack](adr/0001-stack.md)
- [ADR 0002: Orchestration and run visibility](adr/0002-orchestration-visibility.md)
- [ADR 0003: GUI-first product surface](adr/0003-gui-first.md)
- [ADR 0004: Stage 8 auth and UI libraries](adr/0004-auth-ui-libraries.md)
- [Interface design](interface-design.md) — console page inventory, htmx contracts, wireframes.
- [Test strategy](test-strategy.md) — pyramid, isolation rules, counted predictions, evidence policy.
- [Runbook](runbook.md) — daily ops, backup/restore, troubleshooting.
- [DQA rules](dqa-rules.md) — six DAMA-tagged rules, severity semantics, quarantine-not-drop.

## Conventions

- One concern per document; decisions recorded as ADRs with context, decision, consequences.
- Claims about behaviour are backed by tests or captured evidence; no invented metrics.
- Private study notes live outside this repository, in a gitignored `private/` directory.
