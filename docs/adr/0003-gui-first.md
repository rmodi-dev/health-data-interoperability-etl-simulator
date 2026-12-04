# ADR 0003: GUI-first product surface

- Status: accepted
- Date: 2026-12-04

## Context

The pipeline was initially exercised through Make targets and a Python CLI. That is adequate for an engineer but presents the project as a script rather than a product, and hides the behaviour (quality gating, lineage, run progress) that the project exists to demonstrate.

## Decision

The primary user interface is a server-rendered web console (FastAPI + Jinja2 + htmx): authenticated simulator controls, live run progress, DQA findings explorer, per-result lineage and FHIR browsing. Dagster provides the orchestration engine and an ops GUI for runs and assets. The CLI and Make targets remain as secondary, ops-oriented entry points.

## Consequences

- Authentication and authorisation become product requirements, not optional extras (ADR 0001 stack choice: fastapi-users + OIDC).
- Run triggering and progress rendering integrate with Dagster rather than duplicating orchestration state.
- Every console page needs an acceptance test; htmx keeps these testable with FastAPI's TestClient without a Node toolchain.
- CLI paths stay covered so headless operation and CI remain possible.
