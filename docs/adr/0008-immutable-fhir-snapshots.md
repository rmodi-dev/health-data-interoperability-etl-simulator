# 0008 — Immutable FHIR snapshots; corrections are new logical resources

Status: accepted (2026-12-22)

## Context

`fhir.resource` is keyed by `(resource_type, logical_id, version_id)` with a static
`version_id="1"` and `ON CONFLICT DO NOTHING` on publish. The curated layer is insert-only:
`core.lab_result.staged_result_id` is UNIQUE and `promote_staged_result` is idempotent on it.
A corrected HL7 restatement arrives as a new message (new control id) → new staged row →
new core result. No code path updates a curated row in place.

## Decision

Document the immutable-snapshot contract explicitly:

- Each curated result projects to an immutable FHIR snapshot at version 1.
- A correction/amendment is a new snapshot: a new `Observation` and `DiagnosticReport`
  logical id (status `corrected`), linked to the same `Patient` / `LabOrder` / `Specimen`
  identity. The original snapshot is never rewritten.
- Re-publishing is idempotent: an existing `(type, logical_id, version)` row is left untouched.
- `version_id` is reserved for a future server-managed revision history; no code path today
  produces a second version of the same logical id.

## Consequences and known boundaries

- Amendment history is preserved across snapshots rather than by version bumps.
- The read paths (`fhir_api.read_resource`, `queries.fhir_one`) order by `version_id.desc()`,
  a string sort. This is correct while only `"1"` exists; any future multi-version support
  must introduce numeric ordering before versions exceed single digits.
- In-place mutation of a core row is outside the contract; if it occurred, publish would keep
  the stale v1 payload (conflict-do-nothing). The integration suite pins the supported
  amendment path (new message → new snapshot).
