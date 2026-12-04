# Test strategy

## Pyramid

1. **Unit (pure logic, no I/O):** framing codec, HL7 parser, generator determinism and flag derivation, model metadata, compose/Makefile static invariants. Fast, run everywhere including Windows without a database.
2. **Integration (real PostgreSQL):** migrations round-trip and model/migration parity; idempotent land/stage; listener end-to-end ACK behaviour; feed replay. Marked `integration`; skipped with an explicit reason when Postgres is unreachable, so DB-less environments stay green.
3. **Manual gates (runtime truth):** VM bring-up transcript, stack gates (`make up/feed/db-shell`), and later console acceptance and public-HTTPS gates. Captured as evidence, never asserted from memory.

## Isolation rules (learned the hard way)

- The test database is `hios_test`, created from **migrations** (never `create_all`), dropped at session teardown. The real `hios` database is never touched by tests.
- Listener commits are **real commits** through their own sessions; a rollback-per-test fixture only covers the test's own session. Therefore an autouse fixture **truncates the medallion before each integration test**, ordered before `db_session` opens its transaction (a concurrent TRUNCATE would otherwise block on its locks).
- Deterministic generators mean two tests can produce the same natural key; without truncation, deduplication silently returns another test's rows. Isolation is what makes idempotence assertions meaningful.

## Counted predictions and observed evidence

Every delivery states the expected pass/skip counts before execution; observed counts are recorded afterwards. CI run numbers are observed from the Actions UI, never predicted. A mismatch between prediction and observation is investigated, not rounded away.

## Three-machine gate

- **Windows:** ruff format/check, pyright, pytest (unit + skipped integration).
- **VM:** full suite against real Postgres plus the stage's runtime gate.
- **CI:** ephemeral Postgres with a random per-run credential; least-privilege tokens; release job only on tags.

## What is deliberately not unit-tested

Container networking, Hyper-V provisioning and cloud-init first boot: these are manual gates with transcripts. UI behaviour arrives with Stage 8 as TestClient acceptance tests per page contract in [interface design](interface-design.md).

## Evidence policy

No benchmark, uptime or throughput claim without a captured artifact under `docs/evidence/`. Known defects are documented with cause and fix status; synthetic data is labelled on every data-facing surface.
