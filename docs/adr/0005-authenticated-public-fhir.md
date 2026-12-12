# ADR 0005: the public FHIR endpoint is authenticated

- Status: accepted
- Date: 2026-12-12
- Amends: FR-11 (requirements.md) and the Stage 9 scope row (implementation-plan.md)

## Context

FR-11 specified a "public read-only FHIR API … without credentials", verified by an
HTTPS request from outside the tailnet. Funnel is enabled per host:port, not per
path, so exposing the port publishes every route on it. An unauthenticated FHIR
read endpoint would therefore serve patient-shaped records — synthetic here, but
patient-shaped — to anyone holding the URL, with no attribution of who read what.
For a system presented as a health information system, that is the wrong default
to demonstrate, regardless of the data being synthetic.

## Decision

The FHIR facade at `/fhir/*` is **publicly reachable but authenticated**:

- A console session (viewer or above) is required. Anonymous requests receive
  `401` with an `OperationOutcome`, not an HTML redirect.
- Every read and search writes an audit row (`fhir_read`, `fhir_search`) naming the
  account, resource type and identifier.
- Read-only: `read` and `search-type` only. No create/update/delete/history
  interactions are implemented or declared.
- The CapabilityStatement declares only implemented interactions and search
  parameters. The project's profile urn contains spaces and is therefore reported
  as documentation, never as a `profile` canonical.

"Public" in Stage 9 henceforth means *reachable from the public internet over
Tailscale Funnel*, not *readable without signing in*.

## Consequences

- The Stage 9 mobile-network gate becomes: sign in from a device off the tailnet,
  then read `/fhir/metadata` and a resource. Registration stays open (2026-12-10),
  so a reviewer can self-serve a viewer account.
- FR-11's original wording is superseded by this ADR; the requirements table carries
  an amendment note rather than being silently rewritten.
- Read traffic is attributable, and the audit trail is demonstrable in the console.
- An unauthenticated public demo of FHIR payloads is explicitly not offered.
