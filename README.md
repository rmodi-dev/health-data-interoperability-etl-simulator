# Health Data Interoperability & ETL Simulator

[![CI/CD](https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/actions/workflows/ci-cd.yml/badge.svg)](https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/actions/workflows/ci-cd.yml)

A synthetic-data-only lab-results interoperability pipeline: HL7 v2.5.1 over MLLP is landed raw, normalised, quality-gated and curated into PostgreSQL, then served as a FHIR R4B read API and an authenticated web console.

> **Status: early development.** The project is being built in small, verified steps — scaffolding and configuration foundation are in place; pipeline, console and API land in subsequent stages. This is portfolio work with synthetic data, not production experience.

## Scope

- **All data is synthetic.** No real patient data, no PHI, anywhere.
- FHIR output targets R4B (4.3.0); the mapped subset is AU Core-inspired, not AU Core conformant.
- No benchmark, uptime or throughput claims appear without a captured artifact in `docs/evidence/`.

## Planned capabilities

- Register/login plus federated sign-in (Google, Microsoft, GitHub).
- Simulator console: generate parameterised synthetic feeds, upload instrument-result files, replay landed messages.
- Quality-gate findings, run progress and per-result lineage dashboards.
- FHIR R4B read API with a public HTTPS demo endpoint (Tailscale Funnel; origin loopback-only).

## Quick start

```bash
git clone https://github.com/rmodi-dev/health-data-interoperability-etl-simulator.git
cd health-data-interoperability-etl-simulator
uv sync
uv run pytest -q
uv run ruff check .
uv run pyright
```

## Documentation

- [Design decisions and conventions](docs/decisions.md)
- [VM infrastructure](infra/README.md)

## Licence

MIT — see [LICENSE](LICENSE).
