# Runbook

Ops-oriented companion to the GUI-first console. Commands run on the lab VM unless stated.

## Daily operations

```bash
make up            # build + start postgres and mllp (loopback-only)
make ps            # health at a glance
make logs          # tail stack logs
make feed          # synthetic batch: count 10, seed 42
make db-shell      # interactive psql
make down          # stop stack, keep data volume
make db-clean      # stop AND delete the volume (destructive)
make pipeline      # headless Dagster refresh: gate -> promote -> publish
make dagster-up    # Dagster ops GUI on 127.0.0.1:3000 (dg dev)
make web           # web console on 127.0.0.1:8000 (foreground)
make web-up        # web console container on 127.0.0.1:8000 (compose api service)
```

## Backup and restore drill

Dumps are plain SQL, restored with `ON_ERROR_STOP=1` so a failing statement aborts rather than leaving a partial database. Because a dump recreates schemas and tables, it restores only into an empty database; `make db-restore` refuses otherwise.

Dumps contain password and session-token hashes. The data is synthetic, but those are still credentials: `backups/` is gitignored and dumps are never committed. Count snapshots and the transcript belong in `docs/evidence/`.

Stop the writers before starting so the before and after snapshots are comparable. Step 3 deletes the data volume — the dump taken in step 2 is what brings it back.

```bash
# 0. quiesce: stop the api and mllp writers, keep postgres
docker compose stop api mllp

# 1. snapshot before
uv run python -m hios.ops counts > /tmp/hios-before.json

# 2. take the dump
make db-backup                      # prints the path it wrote
DUMP=$(ls -t backups/hios-*.sql | head -1)
echo "$DUMP"

# 3. destroy the volume and start an empty postgres (DESTRUCTIVE)
make db-clean && make db-up

# 4. the guard must pass on the fresh volume
uv run python -m hios.ops assert-empty

# 5. restore
make db-restore FILE="$DUMP"

# 6. snapshot after and compare — identical output is the proof
uv run python -m hios.ops counts > /tmp/hios-after.json
diff /tmp/hios-before.json /tmp/hios-after.json && echo "COUNTS MATCH"

# 7. schema agrees with the models
uv run alembic check

# 8. bring the stack back and confirm the app reads the restored data
make up && make web-up
curl -s -o /dev/null -w 'healthz=%{http_code}\n' http://127.0.0.1:8000/healthz
```

A passing drill prints `COUNTS MATCH`, reports no upgrade operations from `alembic check`, and returns `healthz=200`, with the console showing the same layer counts as before. A captured run is recorded in [docs/evidence/stage10-backup-restore.md](evidence/stage10-backup-restore.md).

`make db-backup` writes `backups/hios-<UTC timestamp>.sql` through a `.part` file that is renamed only on success, so a failed dump never masquerades as a usable backup. `make db-counts` prints the same JSON snapshot on demand.

## Troubleshooting

| Symptom | Likely cause | Action |
| --- | --- | --- |
| `ConnectionRefusedError … 2575` or `service "postgres" is not running` | Stack is down (a previous gate ended in `make down`) | `make up`, then `make ps` |
| Integration tests skip: "PostgreSQL not reachable" | Postgres container not running | `make db-up` or `make up` |
| Feed raises mid-send | Listener-side exception or teardown reset | `docker compose logs mllp --tail 40`; client no longer masks teardown errors, so the traceback shows the real failure |
| Counts higher than a gate predicts | Volume persists across `down`/`up`; earlier gates' rows remain | Compute expected counts including prior rows, or `make db-clean` for a pristine gate |
| No guest IPv4 after provisioning | KVP reports late; bootstrap still running | Wait; or tailnet name; or Hyper-V console `ip -4 addr` |
| Management IP unreachable right after bring-up | NIC is hot-added only after bootstrap confirmation (step 9/10) | Expected until step 9/10 completes |
| Rebuilt seed does not reconfigure an existing VM | `instance-id` equals VM name; cloud-init runs once per instance | Provision the next free VM name |
| `Start-VM` fails 0x80070005 after seed rebuild | Rebuilt VHDX lost the per-VM SID ACE | Scripts re-grant; if manual, `icacls` the VM SID |
| PowerShell script dies on first ssh probe | Windows PowerShell 5.1 turns native stderr into terminating errors under EAP=Stop | Scripts wrap probes with an EAP guard; keep it when editing |
| pre-commit "fix end of files"/"trailing whitespace" Failed on first pass | The hooks fixed real bytes (missing final newline, trailing spaces); that is their job | `git add -u`, re-run pre-commit, then commit |
| SSH "Permission denied" right after a host restart | A reconnecting VPN/agent can change which keys the client offers or which host you reach | `ssh -vvv` and read the "Offering" lines; console break-glass remains the recovery path |

## VM platform reference

Provisioning, seed handling, reachability matrix and platform verification live in infra/README.md. The console break-glass password exists for network/SSH failure; SSH remains key-only.

## Escalation path

Console degraded banner → `make ps` → `docker compose logs <service>` → platform gate in infra/README → Hyper-V console. Each step narrows the layer: application, container, guest OS, hypervisor.

## Run history persistence

`make pipeline` and `make dagster-up` set `DAGSTER_HOME` to the gitignored `.dagster_home/` so run history survives restarts and the console can read it. Without it Dagster uses a temporary directory that is deleted on exit.

## Federated sign-in (OIDC)

Set provider client id/secret pairs in `.env` (see `.env.example`); a provider with empty credentials is not offered. Register callback URLs as `<base>/auth/<provider>/callback`. `SECRET_KEY` signs the transient Authlib state cookie; use a strong random value outside the lab.

## Console operator actions

Operators and admins work from `/console/simulator`. **Send batch** launches a Dagster run of `simulate_feed_job` (count 1–500, seed, malformed ratio 0–1) through GraphQL `launchRun`; the returned panel polls `/console/runs/{id}/status` every 2 s and stops itself when the run reaches SUCCESS, FAILURE or CANCELED. Dagster must be running (`make dagster-up`); when it is not, the panel shows the failure instead of inventing progress. Each run has a detail page at `/console/runs/{id}` with step counters and a log tail, and the run-history table links to it. **Gate, promote, publish** still runs in place and reports its counts. `/console/upload` lands an HL7 v2 ORU^R01 file (≤1024 KiB, ≤500 messages) through the MLLP path and gates it. `/console/messages` lists landed messages; operators can replay one idempotently. All actions are CSRF-protected and audited; out-of-range input returns 422 with field messages.

## Remote GUI review and federated sign-in

Serve the console tailnet-only: `sudo tailscale serve --bg --https=443 http://127.0.0.1:8000`.
Set `PUBLIC_BASE_URL=https://<host>.ts.net` in `.env` (the URL browsers use); OIDC `redirect_uri`
values are built from it so they match the provider-registered callbacks exactly, independent of
proxy headers. Run `make web-up` after editing `.env`.

Federated sign-in buttons appear on `/login` only for providers whose credentials are present.
Create one OAuth application per provider, each with redirect URI
`https://<host>.ts.net/auth/<provider>/callback`, then set these six variables in `.env`:

| Variable | Where it comes from |
| --- | --- |
| `GOOGLE_CLIENT_ID` | Google Cloud Console → OAuth client ID (Web application) |
| `GOOGLE_CLIENT_SECRET` | same OAuth client |
| `MICROSOFT_CLIENT_ID` | Microsoft Entra → App registration → Application (client) ID |
| `MICROSOFT_CLIENT_SECRET` | same app → Certificates & secrets → client secret value |
| `GITHUB_CLIENT_ID` | GitHub → Settings → Developer settings → OAuth Apps |
| `GITHUB_CLIENT_SECRET` | same OAuth App → generated client secret |

Leave a pair empty to hide that provider. The browser reaches the ts.net callback over the
tailnet; the VM exchanges the code server-side over its internet route. `SECRET_KEY` signs the
transient Authlib state cookie — use a strong random value outside the lab.

### Dagster UI exposure policy

The Dagster webserver (OSS) has **no authentication of its own**; signing out of the console does
not and cannot gate it. While `tailscale serve --https=8443` is active, anyone on the tailnet can
open it. Default posture: keep it un-served (`sudo tailscale serve --https=8443 off`) and reach it
only through an SSH forward (`ssh -N -L 3000:127.0.0.1:3000 hios@<vm>`), with
`DAGSTER_UI_URL=http://127.0.0.1:3000`. The console shows the Dagster UI link to **admins** even
when the URL is loopback, with an on-page SSH-forward reminder; viewers and public visitors never
see a loopback link. The console's `/console/runs` page reads run history server-side over GraphQL
and therefore works remotely without exposing Dagster. If you deliberately re-enable the 8443
Serve for a demo, treat the Dagster UI as tailnet-public for that window and turn it off afterwards.

## User management (admins)

Bootstrap the first admin on the lab VM: `uv run python -m hios.auth bootstrap-admin`
(prompts for email and password; creates the account as admin, or promotes an existing
account — a supplied password is ignored when promoting). Admins manage accounts at
`/admin/users`: change role (viewer/operator/admin) or deactivate/reactivate. You cannot
change your own role or active status, so at least one active admin always remains.
Deactivation immediately invalidates the account's existing sessions. All changes are audited.

Entra secret reminder: `MICROSOFT_CLIENT_SECRET` must be the secret's **Value** column (shown
once at creation), not its **Secret ID**. Error AADSTS7000215 means the ID or a stale value was
used; create a new client secret, copy the Value, update `.env`, and run `make web-up`.

Google sign-in requires an accurate VM clock. The VM uses chrony, not systemd-timesyncd:
if callbacks fail with "The token was issued in the future", check `chronyc tracking`
("System time ... slow of NTP time") and step the clock with `sudo chronyc makestep`, then
re-check `chronyc tracking` (the offset should be milliseconds). `timedatectl timesync-status`
does not apply here; it only works with systemd-timesyncd.

Deferred (after the initial plan): an authenticated, websocket-aware reverse proxy for the
Dagster UI so the deep UI can ride the console session. Until then the deep UI stays
loopback-bound and reaches remote reviewers via `ssh -N -L 3000:127.0.0.1:3000 hios@<vm>`.

## Microsoft account types and the issuer claim

Microsoft's `/common/v2.0` discovery document publishes `"issuer": "https://login.microsoftonline.com/{tenantid}/v2.0"` — a template. Authlib compares the
ID token's `iss` claim to that string literally, so sign-in fails with
`InvalidClaimError: Invalid claim: 'iss'`. Set `MICROSOFT_TENANT_ID` in `.env` to a concrete
tenant so discovery returns a concrete issuer:

- `consumers` — personal Microsoft accounts (Outlook/Hotmail/Live). Discovery issuer is
  `https://login.microsoftonline.com/9188040d-6c67-4c5b-b112-36a304b66dad/v2.0`.
- your **Directory (tenant) ID** (Entra → App registration → Overview) — work/school
  accounts in that directory.

The tenant must also be permitted by the app registration's *Supported account types*.
Run `make web-up` after editing `.env`. Provider failures now render a message on the
sign-in page and log the full traceback to `docker compose logs api`.

## Guest clock and federated sign-in

OIDC ID tokens are validated against the guest clock (`iat`, 120-second leeway). If Google or
Microsoft sign-in fails with "The token was issued in the future", the guest clock is behind —
GitHub keeps working because plain OAuth2 has no ID token. Check and correct:

```bash
chronyc tracking | grep "System time"
sudo chronyc makestep
```

Two host-side conditions cause large offsets on this Hyper-V lab and should stay fixed:

- The Windows host clock must itself be synchronised (`w32tm /query /status` should not report
  "not synchronized"); `w32tm /resync` corrects it.
- The Hyper-V **Time Synchronization** integration service pushes host time into the guest and
  conflicts with chrony. Keep it disabled for this VM so chrony is the sole authority:
  `Disable-VMIntegrationService -VMName <vm> -Name "Time Synchronization"` (reverse with
  `Enable-VMIntegrationService`).

The guest carries `deploy/chrony-makestep.conf` as `/etc/chrony/conf.d/99-hios-makestep.conf`
(`makestep 1 -1`), so any offset above one second is stepped rather than slewed — including after
a host sleep/resume. Install it with:

```bash
sudo install -m 0644 deploy/chrony-makestep.conf /etc/chrony/conf.d/99-hios-makestep.conf
sudo systemctl restart chrony
```

## Public demo hardening and exposure (Stage 9)

Registration is **open** by decision (2026-12-10): visitors may self-register as `viewer`;
the synthetic-data banner and the audit trail are the controls, and admins manage roles at
`/admin/users`. `POST /login` and `POST /register` are rate-limited to 10 attempts per
5 minutes per client IP, per route (in-memory, per process; resets on restart). Rejections
return 429 and log the key; they never write to the audit table. Client IPs rely on uvicorn
honouring `X-Forwarded-For` from the loopback-connected tailscaled (host networking).

Exposure is **Tailscale Funnel**, enabled per host:port — every route on the port becomes
public, including `/register` and `/auth/*`. Enable only for a demo window, after the
hardening gates are green:

```bash
sudo tailscale funnel --bg --https=443 http://127.0.0.1:8000
tailscale funnel status
```

Return to tailnet-only afterwards:

```bash
sudo tailscale funnel --https=443 off
sudo tailscale serve --bg --https=443 http://127.0.0.1:8000
```

The Dagster UI is never Funnel-exposed; it stays loopback-bound with the SSH-forward path.

## Testing the FHIR API with an HTTP client

`/fhir/*` is authenticated by the **console session cookie** (`hios_session`), not by a
bearer token or API key (ADR 0005). Any HTTP client works — Bruno keeps collections as
local files, Postman and Insomnia are equally usable but need an account for saved
collections. A client with no session receives `401` with an OperationOutcome; that is
the API working, not failing.

Use the HTTPS URL (`https://<host>.ts.net`), not `http://127.0.0.1:8000`: behind the
TLS-terminating proxy the session cookie is flagged `Secure`.

### Option A — reuse a browser session (quickest)

1. Sign in to the console in your browser.
2. Open DevTools → Application (Chrome) / Storage (Firefox) → Cookies → the site.
3. Copy the **value** of `hios_session`. It is `HttpOnly`, so page JavaScript cannot read
   it, but DevTools can.
4. In your client, add the request header `Cookie: hios_session=<value>` and send
   `GET /fhir/metadata`.

The cookie is a credential: do not paste it into a shared collection, a screenshot or
the repo. Sessions expire after 12 hours.

### Option B — sign in from the client itself

Both Postman and Insomnia keep a cookie jar per workspace, so the session persists
across requests once set.

1. `GET https://<host>.ts.net/login` — returns 200 and sets the `hios_csrf` cookie.
2. Open the client's cookie manager and copy the `hios_csrf` value.
3. `POST https://<host>.ts.net/login` with `Content-Type: application/x-www-form-urlencoded`
   and body fields `email`, `password`, `csrf_token=<hios_csrf value>`.
4. The response is `303` and sets `hios_session`; the jar stores it. Turn off
   "follow redirects" if you want to inspect the 303 rather than the page it leads to.
5. Send the FHIR requests below; no further auth steps are needed.

`POST /login` is rate-limited to 10 attempts per 5 minutes per client IP. Repeated
sign-ins during testing can return `429`; wait, or reuse the session from step 4.
`SameSite=Lax` is a browser rule and does not restrict a non-browser client.

### curl (no install, reproducible)

```bash
BASE=https://<host>.ts.net
JAR=$(mktemp)
read -rsp 'Password: ' PW; echo
curl -s -c "$JAR" -o /dev/null "$BASE/login"
CSRF=$(grep hios_csrf "$JAR" | awk '{print $NF}')
curl -s -b "$JAR" -c "$JAR" -o /dev/null -w 'login=%{http_code}\n' \
  -X POST "$BASE/login" \
  --data-urlencode "email=reviewer@example.org" \
  --data-urlencode "password=$PW" \
  --data-urlencode "csrf_token=$CSRF"
curl -s -b "$JAR" -H 'Accept: application/fhir+json' "$BASE/fhir/metadata"
rm -f "$JAR"
```

`login=303` means the session was issued. The jar file holds a live credential — the
`rm` at the end is deliberate. Use a throwaway reviewer account, not an admin.

### Requests

| Method and path | Purpose | Query parameters |
| --- | --- | --- |
| `GET /fhir/metadata` | CapabilityStatement (R4B 4.3.0) | none |
| `GET /fhir/Patient` | Search patients | `identifier`, `_count` |
| `GET /fhir/Observation` | Search observations | `patient`, `_count` |
| `GET /fhir/Specimen` | Search specimens | `patient`, `_count` |
| `GET /fhir/DiagnosticReport` | Search reports | `patient`, `_count` |
| `GET /fhir/{type}/{id}` | Read one resource | none |

`patient` matches `subject.reference` exactly (`Patient/<id>`); `identifier` matches the
first identifier value written by the projection; `_count` is 1–100, default 20.
Responses are always `application/fhir+json` — the server does not negotiate on `Accept`,
so sending the header is convention, not a requirement. Every read and search writes an
audit row naming the account.

| Status | Body | Meaning |
| --- | --- | --- |
| 200 | resource or Bundle | success |
| 400 | OperationOutcome | unknown search parameter, or `_count` invalid |
| 401 | OperationOutcome | no session — sign in first |
| 404 | OperationOutcome | unsupported resource type, or nothing published under that id |

Search parameters on a **read** are ignored, not rejected, per FHIR. There is no write
surface: only `read` and `search-type` are implemented and declared. Machine-to-machine
tokens are not offered; adding them would need a new ADR.

## Audit trail

Every security-relevant action appends a row to `auth.audit_log` naming the account, the action, a detail string, the client address and a UTC timestamp. The client address is bound per request and read by the audit writer, so actions performed inside service functions are attributed as well as route-level ones. Rows written outside an HTTP request (the `bootstrap-admin` CLI, scheduled work) carry a null address, as do rows predating migration 0004.

Behind Tailscale the address is the visitor's own: tailscaled connects from loopback, uvicorn trusts that peer's forwarded headers, and the forwarded address becomes the client host.

```bash
docker compose exec -T postgres psql -U hios -d hios -c \
  "select a.created_at, u.email, a.action, a.client_ip, a.detail from auth.audit_log a left join auth.app_user u on u.id = a.user_id order by a.created_at desc limit 20;"
```

FHIR capability reads are audited as `fhir_metadata`, alongside `fhir_read` and `fhir_search`. Anonymous requests are rejected with `401` and are **not** written to the audit table: an unauthenticated caller could otherwise grow the table without bound. Credential endpoints are rate-limited instead, and those rejections are logged rather than audited.

## Monitoring

Two surfaces. `/console/health` shows live probes of the database, the MLLP listener and Dagster, refreshed every 10 seconds, with failures reported as degraded status and the underlying error text. It needs no extra containers and no Docker socket.

Metrics history runs alongside the stack: `make up` starts Prometheus (v3.17.0) and postgres-exporter (v0.21.1) with everything else. Prometheus is capped at 384 MiB with 24 h / 256 MB retention and the exporter at 64 MiB, so they cannot starve Postgres or Dagster on the 8 GB VM. Both publish loopback-only (9090 and 9187); reach Prometheus from your machine with `ssh -N -L 9090:127.0.0.1:9090 hios@<vm>`.

```bash
make monitoring-up      # also part of make up; useful after monitoring-down
sleep 35                # first scrape interval is 30s
curl -s http://127.0.0.1:9187/metrics | grep -m1 '^pg_up'
curl -s http://127.0.0.1:9090/api/v1/targets | python3 -c "import json,sys; d=json.load(sys.stdin); print([(t['labels']['job'], t['health']) for t in d['data']['activeTargets']])"
docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}'
```

Expect `pg_up 1` and both targets `up`. `make monitoring-down` stops and removes the two containers but keeps the `promdata` volume; `make down` stops them with the rest of the stack. Note that `make db-clean` deletes **all** volumes, `promdata` included. The exporter receives its connection string through `DATA_SOURCE_NAME`, which the 0.21 line keeps as the supported way to pass secrets by environment.

## Sessions, caching and sign-out

Signed-in pages and API payloads are served with `Cache-Control: no-store`, so a browser does not re-serve a stored copy after sign-out. Some browsers restore pages from the back/forward cache regardless, so every page also reloads itself when restored from that cache; the fresh request is then redirected to sign-in.

Signing out in one tab records a marker in `localStorage`. Every other tab of the same origin receives a `storage` event and reloads, which the server answers with a redirect to sign-in. Where storage is unavailable (private browsing, blocked storage) the marker is skipped and those tabs update on their next request instead.

Anonymous callers are handled by one rule, applied everywhere: a browser form post navigates to `/login`; an htmx request receives `401` with an `HX-Redirect` header, so no sign-in page is ever swapped into a fragment slot; the JSON endpoints `/whoami` and `/admin/ping` keep a machine-readable `401`. A signed-in account whose role is too low still gets `403` — that is a permission answer, not a sign-in prompt.

An expired session is discovered on the next request rather than broadcast, because nothing signals it at the moment it lapses.

## Building and verifying the install artifacts

`make build` produces an sdist and a wheel in `dist/` (gitignored). `make dist-check` opens the newest wheel and confirms it carries the console's templates and scripts — a wheel that installs but ships no templates fails only when it renders its first page, so the check reads the artifact rather than the source tree.

The **repository** is the unit of reproduction: it carries the lockfile, migrations, Compose file, Makefile and deployment config. The sdist is a Python-package archive and intentionally does not contain those; use a clone to run the stack.

A clean clone proves the project stands up without anything left over in a working directory. Run it outside the working repo:

```bash
rm -rf /tmp/hios-clean
git clone https://github.com/rmodi-dev/health-data-interoperability-etl-simulator.git /tmp/hios-clean
cd /tmp/hios-clean
git rev-parse --short HEAD
uv sync
uv run pytest -q          # unit tests pass; integration tests skip (no .env)
uv run ruff check .
uv run pyright
uv build
uv run python -m hios.dist_check
```

Then install the wheel into a throwaway environment and render a template from the installed package, which is what proves the assets travelled with it:

```bash
uv venv /tmp/hios-wheel-venv
uv pip install --python /tmp/hios-wheel-venv/bin/python dist/*.whl
/tmp/hios-wheel-venv/bin/python - <<'PY'
import pathlib
import hios
from jinja2 import Environment, FileSystemLoader

root = pathlib.Path(hios.__file__).parent / "web" / "templates"
env = Environment(loader=FileSystemLoader(str(root)))
html = env.get_template("base.html").render(
    user=None, csrf="t", active_nav="", dagster_ui_url="",
    dagster_is_loopback=False, oidc_providers=[],
)
assert "HIOS" in html
print("wheel-templates-ok", hios.__version__)
PY
cd ~/health-data-interoperability-etl-simulator
```

Expect the unit count with every integration test skipped, `ruff`/`pyright` clean, `dist-check` reporting all required members present, and `wheel-templates-ok 0.1.0`. Remove `/tmp/hios-clean` and `/tmp/hios-wheel-venv` when finished; neither is part of the project.
