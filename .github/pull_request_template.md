# Pull Request

## What changed

<!-- One or two sentences. Link the issue or ADR if there is one. -->

## Gate evidence

- [ ] `uv run ruff format .` and `uv run ruff check .` clean
- [ ] `uv run pyright` clean
- [ ] `uv run pytest -q` — unit count observed: ____ passed, ____ skipped
- [ ] Full suite against real PostgreSQL — observed: ____ passed
- [ ] Runtime behaviour exercised manually where applicable
- [ ] Container rebuilt on the VM if `src/` changed (`make web-up`)
- [ ] CI green on the pushed commit — run number: #____

## Counts

Predicted delta: ____ · Observed delta: ____ · If they differ, why:

## Honesty check

- [ ] No new benchmark, uptime or throughput claim without an artifact in `docs/evidence/`
- [ ] Test counts predicted before the change and recorded after it
- [ ] Synthetic data only; nothing private committed

## Hygiene: Schema and dependencies

- [ ] No `.env`, dumps, `private/`, `.dagster_home/` or `dist/` staged
- [ ] Model change ships with an Alembic revision, and `alembic check` reports no drift
- [ ] Dependency change ships with a regenerated `uv.lock`

## Documentation

- [ ] Docs and evidence updated in this same change
- [ ] Cross-references resolve; prose is not hard-wrapped
- [ ] Evidence captured under `docs/evidence/` for any runtime claim
- [ ] Ledger updated if this closes a stage
- [ ] No benchmark, uptime or throughput claim without an artifact
