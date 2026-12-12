# Stage 10 — backup and restore drill

- **Date:** 2026-12-12 (UTC)
- **Commit under test:** `9595390`
- **Host:** `hios-u2604-a01`, Ubuntu 26.04 on Hyper-V, PostgreSQL 17 in Docker
- **Result:** passed — row counts identical before and after a full volume destroy and restore, no schema drift, application healthy afterwards

The drill dumps the database, deletes the Docker volume, starts an empty PostgreSQL, restores the dump, and compares per-table row counts. The restore is refused unless the target database is empty, so a dump can never be layered onto existing tables.

Dumps contain password and session-token hashes. They are synthetic but remain credentials, so `backups/` is gitignored and no dump is committed. This file records the transcript only.

## Transcript

```text
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ docker compose stop api mllp
[+] stop 2/2
 ✔ Container hios-api-1 Stopped
 ✔ Container hios-mllp  Stopped
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ uv run python -m hios.ops counts > /tmp/hios-before.json
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ make db-backup
wrote backups/hios-20261212-165018.sql (194955 bytes)
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ DUMP=$(ls -t backups/hios-*.sql | head -1)
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ echo "$DUMP"
backups/hios-20261212-165018.sql
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ make db-clean && make db-up
[+] up 3/3
 ✔ Network hios_hios-net   Created
 ✔ Volume hios_pgdata      Created
 ✔ Container hios-postgres Started
Waiting for healthcheck...
postgres healthy
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ uv run python -m hios.ops assert-empty
database is empty: safe to restore
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ make db-restore FILE="$DUMP"
database is empty: safe to restore
SET
SET
SET
SET
SET
SET
 set_config
------------

(1 row)

SET
SET
SET
SET
CREATE SCHEMA
CREATE SCHEMA
CREATE SCHEMA
CREATE SCHEMA
CREATE SCHEMA
CREATE SCHEMA
SET
SET
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
CREATE TABLE
COPY 73
COPY 4
COPY 198
COPY 4
COPY 18
COPY 36
COPY 9
COPY 18
COPY 4
COPY 99
COPY 1
COPY 20
COPY 40
ALTER TABLE
(x42)
CREATE INDEX
(x9)
ALTER TABLE
(x21)
restored backups/hios-20261212-165018.sql
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ uv run python -m hios.ops counts > /tmp/hios-after.json
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ diff /tmp/hios-before.json /tmp/hios-after.json && echo "COUNTS MATCH"
COUNTS MATCH
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ uv run alembic check
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.schemas
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.tables
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.types
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.constraints
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.defaults
INFO  [alembic.runtime.plugins] setting up autogenerate plugin alembic.autogenerate.comments
No new upgrade operations detected.
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ make up && make web-up
[+] up 4/4
 ✔ Image hios-mllp         Built
 ✔ Container hios-postgres Healthy
 ✔ Container hios-mllp     Started
 ✔ Container hios-api-1    Started
[+] up 4/4
 ✔ Image hios-mllp         Built
 ✔ Container hios-api-1    Running
 ✔ Container hios-postgres Healthy
 ✔ Container hios-mllp     Running
hios@hios-u2604-a01:~/health-data-interoperability-etl-simulator$ curl -s -o /dev/null -w 'healthz=%{http_code}\n' http://127.0.0.1:8000/healthz
healthz=200
```

Repeated `ALTER TABLE`, `CREATE INDEX` and Docker build-progress lines are collapsed with a count marker; nothing else is altered. The full log is reproducible by re-running the procedure in the runbook.

## What this demonstrates

- A dump taken from a live database restores into a completely fresh volume with identical row counts across all twelve application tables.
- `ON_ERROR_STOP=1` means a failing statement aborts the restore rather than leaving a partial database.
- The empty-database guard refuses a restore onto populated tables, which is the failure mode plain-SQL dumps otherwise invite.
- After restore, Alembic reports no drift between the models and the migrated schema, and the application serves traffic.

## Not claimed

No recovery-time or throughput figure is asserted: this is a single drill on one lab VM, not a benchmark. The count snapshots were compared with `diff`; the JSON files themselves are temporary and not committed.
