# 0007 — R4B schema validation and a canonical-safe profile URN

Status: accepted (2026-12-22)

## Context

The projection emitted `Observation.referenceRange` bounds as bare decimals; R4B requires
SimpleQuantity. That was fixed in `f6db2bc`. Nothing validated projected payloads against the
R4B definitions, and `PROFILE_DECLARED` contained spaces, which the FHIR `canonical` type
(fhir-core `Uri`, pattern `^\S*$`) rejects — real schema validation would fail on `meta.profile`
alone.

## Decision

- Pin `fhir.resources>=8.4.0,<9` in the dev group only. Its `R4B` sub-package models FHIR 4.3.0;
  tests validate every projected payload with `model_validate`. The runtime closure is unchanged
  (the `--no-dev` production import gate still passes).
- `PROFILE_DECLARED` becomes `urn:hios:profile:au-core-inspired-r4b-subset` — a whitespace-free
  URN, therefore valid canonical syntax.
- No StructureDefinition is published for that URN. The CapabilityStatement continues to report
  it as documentation, not as a `profile` canonical. The boundary is unchanged: an AU Core-inspired
  subset of R4B, not an AU Core conformance claim (AU Core is R4-based). All data remains synthetic.

## Consequences

- Schema regressions in the projection fail the unit suite at the payload level.
- Consumers reading `meta.profile` see a syntactically valid canonical; the honest scope statement
  lives in the module docstring, `SYNTHETIC_NOTE`, the README and this ADR.
