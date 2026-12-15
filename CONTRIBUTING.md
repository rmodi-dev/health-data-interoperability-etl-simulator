# Contributing and local verification

This repository is a portfolio project maintained by one person, but it is built to be reproducible by someone else. This page is the shortest path from a clone to a verified change.

## Ground rules

- **Synthetic data only.** No real patient data or PHI, anywhere, ever. If you find any, treat it as a critical security report rather than an issue.
- **No unbacked claims.** Benchmarks, uptime and throughput figures appear only with a captured artifact in `docs/evidence/`. Test counts are predicted before a change and recorded after it.
- **Migrations are the schema.** Alembic is the only source of truth; `create_all` is never used, including in tests.

## Prerequisites

- Python 3.12, managed by [uv](https://docs.astral.sh/uv/). `uv sync` reads the committed lockfile.
- Docker with the Compose plugin, for the database and the stack.
- Linux or WSL for the `make` targets. The unit suite runs anywhere; the stack targets assume a POSIX shell.

## Setup

```bash
git clone https://github.com/rmodi-dev/health-data-interoperability-etl-simulator.git
cd health-data-interoperability-etl-simulator
uv sync
make hooks        # installs the pre-commit hooks
```

## Two test tiers

Unit tests need no database and no network. Integration tests are marked `integration` and **skip with an explicit reason** when PostgreSQL is unreachable, so a fresh clone stays green without setup.

```bash
uv run pytest -q                    # integration skips without a database
uv run pytest -q -m "not integration"
```

To run the integration tier, bring up PostgreSQL and migrate:

```bash
make env          # once: generates .env with random secrets
make db-up        # loopback-only, waits for the healthcheck
make db-migrate
uv run pytest -q
```

Integration tests create and drop a dedicated `hios_test` database. The application database is never touched, and each test truncates the tables it uses so committed rows cannot leak between tests.

## Running the stack

```bash
make up                                   # mllp, api, monitoring
uv run python -m hios.auth bootstrap-admin
make dagster-up                           # second terminal, for orchestration
```

The console is on `http://127.0.0.1:8000`. Every published port binds to loopback; remote access is a deliberate step documented in the [runbook](docs/runbook.md).

## The gate

Every change passes the same four checks. Nothing merges while CI is red.

```bash
uv run ruff format . ; uv run ruff check . ; uv run pyright
uv run pytest -q                      # unit suite; integration skips without a database
```

Then, on a host with Docker: the full suite against real PostgreSQL, and a manual pass over whatever runtime behaviour the change touches. Rebuild the container when `src/` changes — the api runs a copied snapshot, not your working tree:

```bash
uv run pytest -q                      # full suite against real PostgreSQL
make web-up
```

Push, and record the CI run number from the Actions tab. A predicted run number is not evidence.

CI repeats lint, format check, type check and the full suite against an ephemeral Postgres with a single-run random password, then imports the app with `--no-dev` to prove the runtime closure is complete.

Where runtime behaviour changed, exercise it and capture the output. A green suite is not evidence that a browser flow works.

## Tests

`integration` marks a test that needs PostgreSQL; `slow` marks a noticeably slower one. Markers are strict, so an unregistered marker fails collection.

The session fixture creates a dedicated `hios_test` database, migrates it to head, and drops it afterwards. **The real `hios` database is never touched by tests.** Medallion and auth tables are truncated before each integration test so committed footprints cannot leak between them.

Prefer asserting on controls and behaviour over incidental prose or markup. Several past failures came from assertions that were wrong while the implementation was right.

## Test counts

Predict the **delta** your change makes, then reconcile it against the observed counts. A parametrised test contributes one case per parameter set, and replacing a file changes the count by the difference, not by the number of functions you wrote. When prediction and observation disagree, find out why before moving on — the discrepancy has twice been a real signal.

## Schema and dependency changes

A model change ships with an Alembic revision, and `uv run alembic check` must report no drift afterwards. A dependency change ships with its regenerated `uv.lock` — CI installs with `--locked`, so an out-of-sync lock fails the build.

Dependabot opens weekly pull requests for GitHub Actions, uv and the Dockerfile base image. Image pins in `compose.yaml` are reviewed manually.

## Documentation

- One concern per document; decisions are recorded as ADRs with context, decision and consequences.
- Prose is not hard-wrapped — line flow is left to the reader's window. Fenced blocks keep their natural structure.
- Write for the person reading the repository, not for the person who built it. Build-history narration belongs in the evidence ledger, not in the runbook.
- Every cross-reference resolves, and every claim is backed by a test or an artifact.
- Private notes stay outside the repository. `private/` and `docs/portfolio.md` are gitignored and must never be committed.

## Commits and history

Commit subjects follow `type(scope): summary` — for example `feat(web):`, `fix(proxy):`, `docs:`, `test(db):`. `main` is the working branch. Public history is not rewritten: a mistake gets a follow-up commit, not an amend-and-force-push, so CI run numbers stay attached to real commits.

## Conventions

- Commits use a type prefix: `feat`, `fix`, `docs`, `test`, `refactor`, `chore`, with a scope where it helps (`fix(web):`, `feat(ops):`).
- Decisions are recorded as ADRs with context, decision and consequences. Amend an existing ADR rather than silently diverging from it.
- Documentation and evidence ship in the same commit as the behaviour they describe.
- Markdown prose is not hard-wrapped; line flow is left to the reader's window. Fenced blocks keep their natural structure.
- Claims about behaviour are backed by a test or a captured artifact. No benchmark, uptime or throughput figure without one.
- Comments and docstrings explain why a choice was made.

## Never commit

`.env` or any file holding real credentials; database dumps from `backups/`; the `private/` directory; `.dagster_home/`; build output in `dist/`. These are gitignored, and the pre-commit hooks include private-key and large-file checks. Dumps contain password and session-token hashes even though the data is synthetic.

## Packaging

```bash
make build        # sdist and wheel into dist/
make dist-check   # the wheel must carry the console's templates and scripts
```

The repository, not the sdist, is the unit of reproduction: the lockfile, migrations, Compose file and deployment config live in the clone. The [runbook](docs/runbook.md) has the full clean-clone procedure.

## Security

Please do not open a public issue for a security problem. See [SECURITY.md](SECURITY.md) for the private reporting channel and scope.
