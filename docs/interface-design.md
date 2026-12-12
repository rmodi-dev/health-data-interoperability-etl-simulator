# Interface design

GUI-first per [ADR 0003](adr/0003-gui-first.md). The web console is the product surface; CLI/Make remain secondary ops entry points. Server-rendered Jinja2 + htmx: no Node build chain, pages testable with FastAPI's TestClient, and every form still works without JavaScript (full-page POST fallback).

## Page inventory

| Route | Purpose | Primary interactions | Acceptance test (Stage 8) |
|---|---|---|---|
| `/login`, `/register` | Local auth | form POST; OIDC buttons for Google/Microsoft/GitHub | register→login→session cookie; SSO redirect carries state+PKCE |
| `/console` | Dashboard: stack health, last runs, counts per layer | `hx-get="/console/summary"` `hx-trigger="every 5s"` | summary fragment renders counts; degraded state when Postgres down |
| `/console/simulator` | Generate a synthetic batch | form: count, seed, malformed ratio; `hx-post="/console/runs"` | run created via Dagster; progress panel appears without reload |
| `/console/runs/{id}` | Live run progress + logs | `hx-get="/console/runs/{id}/status"` `hx-trigger="every 2s"` until terminal | status transitions queued→running→success/failed; logs tail renders |
| `/console/upload` | Upload an HL7 file | multipart `hx-post="/console/upload"`; result fragment lists landed/staged/quarantined | malformed rows produce findings, not silent drops |
| `/console/messages` | Landed messages; replay | table with `hx-post="/console/messages/{id}/replay"` | replay returns "already landed" fragment; counts unchanged |
| `/console/findings` | DQA explorer | filters: rule, dimension, severity; `hx-get` with `hx-push-url` | filter changes swap table and URL; quarantined rows link to findings |
| `/console/results/{id}` | Per-result lineage | raw → stg → core → fhir panels, each linking to its payload | every layer present or explicitly absent with reason |
| `/console/fhir` | FHIR browse | type selector + search; read-only | Patient/Specimen/Observation/DiagnosticReport render; profile declaration visible |
| `/admin/users` | Role management (admin) | role select `hx-post` | non-admin receives 403; audit row written |

## Interaction contracts

- **Run trigger:** `POST /console/runs` accepts `{count, seed, malformed_ratio}`; validates ranges server-side (count 1..500, ratio 0..1); returns a run panel fragment with `hx-get` polling. Errors return a fragment with field messages and HTTP 422; htmx swaps it into the form's error slot.
- **Progress polling:** the run panel polls `/console/runs/{id}/status` every 2 s; the fragment includes `hx-trigger="every 2s"` only while non-terminal, so polling stops itself on success/failed. Dagster run state is the single source of truth; the console never keeps a parallel run store.
- **Replay:** `POST /console/messages/{id}/replay` re-sends the landed payload through the ingest path; the response fragment states created-vs-existing per layer, making idempotence visible rather than implied.
- **CSRF:** every mutating form and htmx request carries a per-session token; server rejects mismatches with 403.
- **AuthZ:** viewer read-only; operator trigger/upload/replay; admin user management. Server-side checks on every route; UI hiding is convenience, not control.

## Wireframe sketches

```text
/console/simulator
+--------------------------------------------------------------+
| HIOS console            runs  findings  results  fhir   [user]|
+--------------------------------------------------------------+
| Generate synthetic feed                                      |
|  count [10]  seed [42]  malformed ratio [0.1]   [Generate]    |
|  (form errors appear here, per field)                        |
+--------------------------------------------------------------+
| Run SIM-…  [running]  landed 10  staged 21  quarantined 1     |
|  > land 10/10   > stage 21   > gate 21   (live log tail)      |
+--------------------------------------------------------------+

/console/results/{id}
+--------------------------------------------------------------+
| Result 718-7 Hemoglobin 13.5 g/dL  flag N  status final       |
+----------------+----------------+----------------+-----------+
| raw            | stg            | core           | fhir      |
| control id     | locator OBX-1  | curated id     | Obs/…     |
| sha256 …       | disposition    | patient/order  | version 1 |
| received_at    | passed         | specimen       | profile   |
+----------------+----------------+----------------+-----------+
| DQA findings for this result: (none) | rule DQ-03 …          |
+--------------------------------------------------------------+
```

## Accessibility and fallback

Semantic landmarks, labelled inputs, visible focus, table headers scoped; colour is never the only signal for severity (text labels accompany). Without JavaScript, forms submit full-page and every page remains readable; htmx only accelerates.

## Out of scope for the console

Write access to FHIR (read-only by design); direct SQL editing; orchestration authoring (Dagster's own UI covers ops detail).

## FHIR read API (Stage 9, ADR 0005)

Separate from the HTML browse at `/console/fhir`. Media type `application/fhir+json`;
authenticated (viewer+), read-only, audited. Anonymous callers get `401` with an
OperationOutcome.

| Route | Purpose | Notes |
|---|---|---|
| `GET /fhir/metadata` | CapabilityStatement | R4B (4.3.0); declares only implemented interactions and search parameters |
| `GET /fhir/{type}` | Type search → Bundle `searchset` | `Patient`: `identifier`; `Specimen`/`Observation`/`DiagnosticReport`: `patient`; all: `_count` (1–100, default 20) |
| `GET /fhir/{type}/{id}` | Read latest version | `404` OperationOutcome when not published |

Supported types: Patient, Specimen, Observation, DiagnosticReport. Unsupported types
return `404`; unsupported search parameters return `400` rather than being ignored.
`patient` matches `subject.reference` exactly; `identifier` matches the first
identifier value written by the projection. The profile urn is reported as
documentation, not as a canonical `profile`.
