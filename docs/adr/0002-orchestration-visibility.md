# ADR 0002: Orchestration and run visibility

- Status: accepted
- Date: 2026-12-04

## Context

The project exists to demonstrate pipeline behaviour: quality gating, lineage, run progress. A hand-rolled orchestrator plus custom dashboards would duplicate what a leading data-engineering tool already provides, and would hide runs from reviewers.

## Decision

Dagster provides orchestration (assets, jobs, schedules, sensors) and the ops GUI for runs, logs and asset lineage. The product console triggers runs through Dagster and renders progress from Dagster's run state, rather than maintaining a parallel orchestration store.

## Consequences

- Run visibility is a product feature: the console links live run state; Dagster's UI remains available for ops detail.
- Memory budget: Dagster webserver + daemon ~0.7-1 GB on the 8 GB VM, alongside Postgres 512 MB, API ~256 MB, MLLP ~128 MB.
- Pipeline code stays importable and unit-testable without a running Dagster instance.
