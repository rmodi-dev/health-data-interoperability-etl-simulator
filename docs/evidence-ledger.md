# Evidence ledger

Each stage's closing commit, the CI run that verified it, and the artifact holding the runtime proof. Run numbers marked **(API)** were read from the GitHub Actions API; those marked **(gate)** were observed in the delivery gate. A dash means the run number was not captured — the commit and its CI status are still in the Actions history.

## Platform and pipeline (stages 0–7)

Delivered before the ledger practice was formalised. The commits are in the history and their runs in the Actions tab. Correctness rests on the integration suite against real PostgreSQL and the runtime gates exercised on the lab VM: MLLP framing and replay idempotence, quarantine refusal, promotion idempotence, and scheduled plus triggered Dagster runs.

## Auth, SSO and console (stage 8)

| Commit | CI run | Scope |
| --- | --- | --- |
| `9b35c31` | #71 (gate) | Login and register rate limiting |
| `a2c0ec5` | #72 (gate) | Loopback Dagster link hidden; neutral fixtures |
| `6cff1a5` | #73 (gate) | Routes reconciled to the interface design; 422 field errors |
| `6409405` | #74 (gate) | Simulator-first navigation |
| `6fdfc02` | #75 (gate) | Design system; admin Dagster link |
| `dbebad6` | #76 (gate) | Active-nav highlight, theme toggle, status badges |
| `f870d49` | #79 (gate) | Async MLLP transport in the upload route; real-listener regression test |
| `0873993` | #83 (gate) | Single consistent header nav |
| `e843880` | #84 (gate) | Dashboard label; Dagster link opens in a new tab |
| `3df7c96` | #85 (gate) | Simulator launches a Dagster run; live detail with a self-stopping poller |

## FHIR read API and public exposure (stage 9)

| Commit | CI run | Scope |
| --- | --- | --- |
| `c56bd12` | #88 (gate) | Authenticated FHIR R4B facade; capability statement; search |
| `51a0e90` | #89 (API) | Runbook: driving the API from an HTTP client |
| `9654068` | #91 (gate) | Client address on every audit row; capability reads audited |
| `d4f8c1a` | #92 (gate) | Migration head derived; client-ip assertions scoped to request writes |

Runtime gate: a phone on a third-party VPN with Tailscale off signed in through Google OIDC and read `/fhir/metadata` and a Patient resource; signed out, the same URLs returned `401` OperationOutcome. Audit rows carried the visitor's own address (`138.199.47.217` off-tailnet, `100.72.57.36` on the tailnet).

## Operations (stage 10)

| Commit | CI run | Scope |
| --- | --- | --- |
| `9595390` | #90 (API) | Backup and restore targets; empty-database guard; row-count snapshots |
| `4485bd4` | #93 (gate) | Drill transcript recorded |
| `2cc942a` | #94 (gate) | Health panel; Prometheus and postgres-exporter |
| `2580fd8` | #95 (gate) | Monitoring starts with the stack; cached views after sign-out |
| `1bb038f` | #96 (gate) | Anonymous callers sent to sign-in from every route type; cross-tab sign-out |

Artifact: [stage10-backup-restore.md](evidence/stage10-backup-restore.md). `COUNTS MATCH` across a destroyed and restored volume, no schema drift, `healthz=200`.

Measured footprint on the 8 GB VM: Prometheus 41.7 MiB against a 384 MiB cap, postgres-exporter 9.2 MiB against 64 MiB, with 6.2 GiB still available.

## Packaging and reproduction (stage 11)

| Commit | CI run | Scope |
| --- | --- | --- |
| `2ccafd0` | #104 (API) | Wheel content check; clean-clone procedure |
| `1057c94` | #105 (API) | Table vertical scroll at every viewport height |

Artifact: [stage11-clean-clone.md](evidence/stage11-clean-clone.md). A fresh clone at `7982b75` reproduced **222 passed, 121 skipped**, ruff and pyright clean, wheel with all ten required members, and a template rendered from the installed package.

## Proxied operator tools (ADR 0006)

| Commit | CI run | Scope |
| --- | --- | --- |
| `dbf9ed1` | #106 (gate) | Session-gated proxy; subpath upstreams; role-gated nav |
| `100f5e9` | — | Upstream framing dropped and length recomputed (test corrected) |
| `cd523c4` | — | Sign-out listener injected; Prometheus self-scrape path; SSH hint removed |
| `f22272f` | — | Relay ends when any task finishes or the session cannot be verified |
| `7982b75` | #110 (gate) | Injected listener carries the upstream CSP nonce |

Run #106 failed on a test that asserted the absence of a header Starlette recomputes; the implementation was correct and the assertion was wrong. Fixed at `100f5e9`.

Runtime gate at `7982b75`: admin sees both tools, operator sees Dagster only, viewer sees neither, anonymous callers are sent to sign-in; signing out in a console tab reloads both tool tabs unaided; `/console/runs` still lists history; both Prometheus targets report `up`.

## Not captured

- The subscription relay's 15-second session re-check is a backstop for a client holding a websocket without reloading the document. Because the injected listener now reloads the page immediately, the GUI cannot exercise it and no artifact was recorded for that path.
- No benchmark, uptime or throughput figure exists anywhere in this repository.

## Incident: a PostgreSQL major bump stopped the stack (2026-12-15)

A Dependabot `docker-compose` pull request moved `postgres:17-alpine` to `postgres:19-alpine` and was merged. The 18+ images store data in major-version-specific subdirectories under `/var/lib/postgresql`; the existing `pgdata` volume holds a 17-format directory at `/var/lib/postgresql/data`, so the container refused to start. Because `mllp` and `api` wait on `service_healthy`, the whole stack stayed down.

The container failed its pre-flight check before writing, so the volume was untouched. Restoring the tag to `postgres:17-alpine` brought the stack back with no data loss and no `pg_upgrade`.

Two guards followed. Dependabot now ignores semver-major updates for `postgres` and `prom/prometheus`, and a unit test pins the PostgreSQL image so a major move requires a deliberate edit alongside a dump/restore. The lesson is sequencing: the ignore rules should have shipped with the original Dependabot config rather than after the first incident, because a guard added reactively leaves a window.

The widened SQLAlchemy bound (2.0 to 2.1) also surfaced a deprecation — `Result.tuples()` is deprecated since 2.1.0. The staged-count query now indexes rows directly, which type-checks on both 2.0 and 2.1.

## Documentation review and release (stage 12)

| Commit | CI run | Scope |
| --- | --- | --- |
| `9616a8c` | #111 (gate) | README describes the system as built; verified doc index; Mermaid diagrams; security policy; this ledger and the clean-clone artifact |
| `2743275` | #112 (gate) | Contributing guide, conduct policy, weekly Dependabot, PR gate checklist |
| `587a44b` | #124 (gate) | Base image matches the declared Python; CI builds the runtime image; infrastructure majors guarded |
| — | #125 (gate) | PostgreSQL 17 restored to match the volume format; deprecated `tuples()` call removed |
| — | #126 (gate) | Runbook and plan reflect the system as built; dependency and incident decisions recorded |

A dash marks a short SHA not captured at the time of writing; the commit is identifiable by its CI run.

**Release:** `v0.1.0`, published 2026-12-15 17:20:26 UTC by the release job, not draft and not prerelease. <https://github.com/rmodi-dev/health-data-interoperability-etl-simulator/releases/tag/v0.1.0>

The tag points at the reviewed tree, after the documentation pass rather than before it. Suite at the tag: 347 tests (226 unit, 121 integration) green on Windows, on the lab VM and in CI. The running image reports Python 3.12.16, matching `requires-python`.

The generated release notes were replaced. They had listed only Dependabot pull requests — including the Python 3.15 and PostgreSQL 19 bumps that were reverted before the tag — because the substantive work landed as direct commits rather than pull requests. The hand-written notes describe the release and state that boundary explicitly; they are kept at `docs/release-notes/v0.1.0.md`.

Two README corrections followed the tag rather than a re-tag: the badge block was restored (it had been lost in a copy step) and the suite count was updated from 343 to 347. Published tags are not rewritten; corrections land on `main`.
