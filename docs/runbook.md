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

| Symptom | Likely cause | Action |
|---|---|---|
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

Provisioning, seed handling, reachability matrix and platform verification live in [infra/README.md](../infra/README.md). The console break-glass password exists for network/SSH failure; SSH remains key-only.

## Escalation path

Console degraded banner → `make ps` → `docker compose logs <service>` → platform gate in infra/README → Hyper-V console. Each step narrows the layer: application, container, guest OS, hypervisor.

## Run history persistence

`make pipeline` and `make dagster-up` set `DAGSTER_HOME` to the gitignored `.dagster_home/` so run history survives restarts and the console (Stage 8c-b) can read it. Without it Dagster uses a temporary directory that is deleted on exit.

## Federated sign-in (OIDC)

Set provider client id/secret pairs in `.env` (see `.env.example`); a provider with empty credentials is not offered. Register callback URLs as `<base>/auth/<provider>/callback`. `SECRET_KEY` signs the transient Authlib state cookie; use a strong random value outside the lab.

## Web Console

Run the web console (FastAPI + htmx) to interact with the pipeline via browser:

```bash
make api-up
```

Then open http://127.0.0.1:8000 in your browser. The console provides:

- Dashboard: view counts per medallion layer
- Simulator: trigger synthetic HL7 message generation
- Findings: browse DQA findings with lineage links
- Lineage: trace a message through raw → staging → core → FHIR
- FHIR Browse: view published FHIR resources

The API service runs on loopback only (127.0.0.1:8000) and requires authentication via local or OIDC login.
