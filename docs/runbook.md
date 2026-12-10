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
make dagster-up    # Dagster ops GUI on 127.0.0.1:3000 (interim CLI; dg migration at Stage 11)
make web           # web console on 127.0.0.1:8000 (auth now; console pages at 8c-b)
make web-up        # web console container on 127.0.0.1:8000 (compose api service)
```

## Backup and restore (drill formalised in Stage 10)

```bash
mkdir -p backups
docker compose exec -T postgres pg_dump -U hios -d hios > backups/hios-$(date +%Y%m%d).sql
# restore into a fresh volume:
make db-clean && make db-up
docker compose exec -T postgres psql -U hios -d hios < backups/hios-<date>.sql
```

`backups/` is gitignored. Treat dumps as synthetic-data artifacts, still private.

## Troubleshooting

| Symptom                                                                     | Likely cause                                                                             | Action                                                                                                                  |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| `ConnectionRefusedError … 2575` or `service "postgres" is not running` | Stack is down (a previous gate ended in `make down`)                                   | `make up`, then `make ps`                                                                                           |
| Integration tests skip: "PostgreSQL not reachable"                          | Postgres container not running                                                           | `make db-up` or `make up`                                                                                           |
| Feed raises mid-send                                                        | Listener-side exception or teardown reset                                                | `docker compose logs mllp --tail 40`; client no longer masks teardown errors, so the traceback shows the real failure |
| Counts higher than a gate predicts                                          | Volume persists across `down`/`up`; earlier gates' rows remain                       | Compute expected counts including prior rows, or `make db-clean` for a pristine gate                                  |
| No guest IPv4 after provisioning                                            | KVP reports late; bootstrap still running                                                | Wait; or tailnet name; or Hyper-V console `ip -4 addr`                                                                |
| Management IP unreachable right after bring-up                              | NIC is hot-added only after bootstrap confirmation (step 9/10)                           | Expected until step 9/10 completes                                                                                      |
| Rebuilt seed does not reconfigure an existing VM                            | `instance-id` equals VM name; cloud-init runs once per instance                        | Provision the next free VM name                                                                                         |
| `Start-VM` fails 0x80070005 after seed rebuild                            | Rebuilt VHDX lost the per-VM SID ACE                                                     | Scripts re-grant; if manual, `icacls` the VM SID                                                                      |
| PowerShell script dies on first ssh probe                                   | Windows PowerShell 5.1 turns native stderr into terminating errors under EAP=Stop        | Scripts wrap probes with an EAP guard; keep it when editing                                                             |
| pre-commit "fix end of files"/"trailing whitespace" Failed on first pass    | The hooks fixed real bytes (missing final newline, trailing spaces); that is their job   | `git add -u`, re-run pre-commit, then commit                                                                          |
| SSH "Permission denied" right after a host restart                          | A reconnecting VPN/agent can change which keys the client offers or which host you reach | `ssh -vvv` and read the "Offering" lines; console break-glass remains the recovery path                               |

## VM platform reference

Provisioning, seed handling, reachability matrix and platform verification live in [infra/README.md](../infra/README.md). The console break-glass password exists for network/SSH failure; SSH remains key-only.

## Escalation path

Console degraded banner → `make ps` → `docker compose logs <service>` → platform gate in infra/README → Hyper-V console. Each step narrows the layer: application, container, guest OS, hypervisor.

## Run history persistence

`make pipeline` and `make dagster-up` set `DAGSTER_HOME` to the gitignored `.dagster_home/` so run history survives restarts and the console (Stage 8c-b) can read it. Without it Dagster uses a temporary directory that is deleted on exit.

## Federated sign-in (OIDC)

Set provider client id/secret pairs in `.env` (see `.env.example`); a provider with empty credentials is not offered. Register callback URLs as `<base>/auth/<provider>/callback`. `SECRET_KEY` signs the transient Authlib state cookie; use a strong random value outside the lab.

## Console operator actions

Operators and admins can send a synthetic batch and run gate, promote, publish from the dashboard; both are CSRF-protected and audited. Run history lives in the Dagster UI (`make dagster-up`, 127.0.0.1:3000), linked from the dashboard.

## Remote GUI review and federated sign-in

Serve the console tailnet-only: `sudo tailscale serve --bg --https=443 http://127.0.0.1:8000`.
Set `PUBLIC_BASE_URL=https://<host>.ts.net` in `.env` (the URL browsers use); OIDC `redirect_uri`
values are built from it so they match the provider-registered callbacks exactly, independent of
proxy headers. Run `make web-up` after editing `.env`.

Federated sign-in buttons appear on `/login` only for providers whose credentials are present.
Create one OAuth application per provider, each with redirect URI
`https://<host>.ts.net/auth/<provider>/callback`, then set these six variables in `.env`:

| Variable                    | Where it comes from                                            |
| --------------------------- | -------------------------------------------------------------- |
| `GOOGLE_CLIENT_ID`        | Google Cloud Console → OAuth client ID (Web application)      |
| `GOOGLE_CLIENT_SECRET`    | same OAuth client                                              |
| `MICROSOFT_CLIENT_ID`     | Microsoft Entra → App registration → Application (client) ID |
| `MICROSOFT_CLIENT_SECRET` | same app → Certificates & secrets → client secret value      |
| `GITHUB_CLIENT_ID`        | GitHub → Settings → Developer settings → OAuth Apps         |
| `GITHUB_CLIENT_SECRET`    | same OAuth App → generated client secret                      |

Leave a pair empty to hide that provider. The browser reaches the ts.net callback over the
tailnet; the VM exchanges the code server-side over its internet route. `SECRET_KEY` signs the
transient Authlib state cookie — use a strong random value outside the lab.

### Dagster UI exposure policy

The Dagster webserver (OSS) has **no authentication of its own**; signing out of the console does
not and cannot gate it. While `tailscale serve --https=8443` is active, anyone on the tailnet can
open it. Default posture: keep it un-served (`sudo tailscale serve --https=8443 off`) and reach it
only through an SSH forward (`ssh -N -L 3000:127.0.0.1:3000 hios@<vm>`), with
`DAGSTER_UI_URL=http://127.0.0.1:3000`. The console's `/console/runs` page reads run history
server-side over GraphQL and therefore works remotely without exposing Dagster. If you
deliberately re-enable the 8443 Serve for a demo, treat the Dagster UI as tailnet-public for that
window and turn it off afterwards.

## User management (admins)

Bootstrap the first admin on the lab VM: `uv run python -m hios.auth bootstrap-admin`
(prompts for email and password; creates the account as admin, or promotes an existing
account — a supplied password is ignored when promoting). Admins manage accounts at
`/console/users`: change role (viewer/operator/admin) or deactivate/reactivate. You cannot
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
`/console/users`. `POST /login` and `POST /register` are rate-limited to 10 attempts per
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
