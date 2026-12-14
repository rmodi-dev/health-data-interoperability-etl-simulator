# ADR 0006: Dagster and Prometheus are served through a session-gated proxy

- Status: accepted
- Date: 2026-12-14
- Supersedes: the deferred "authenticated reverse proxy for the Dagster UI" item
- Amends: ADR 0002 (run visibility), the Stage 9 exposure policy in the runbook

## Context

Dagster OSS and Prometheus have no authentication of their own. Tailscale Funnel is enabled per host:port, so every route on the published port becomes internet-reachable. Serving either tool by exposing its port directly would publish run launch/terminate and internal metrics without attribution. The interim workaround was an SSH forward, which works for the operator but is not a product surface and cannot be offered to a reviewer.

## Decision

Both tools are served same-origin through the console application, behind its session and role checks:

- `/dagster/*` requires **operator** or above — that role already launches runs.
- `/prometheus/*` requires **admin** — metrics expose internals.
- Anonymous callers are sent to sign-in; a signed-in role that is too low gets `403`.
- Every proxied request writes an audit row naming the account, method and path.
- Upstreams must be loopback; a non-loopback target is refused rather than proxied.
- Paths are forwarded unchanged. Dagster runs with `--path-prefix /dagster`, Prometheus with `--web.route-prefix=/prometheus`, so each generates its own prefixed URLs and no HTML rewriting is required.
- Dagster's GraphQL subscriptions are relayed over a websocket that resolves the console session before accepting, because the HTTP session middleware does not run for websocket scope.

`dg dev` has no `--path-prefix`, so `make dagster-up` runs `dagster-webserver -l /dagster` in the foreground and `dagster-daemon run` in the background. `dg` remains the tool for scaffolding, checking and launching.

## Consequences

- The SSH-forward workaround and its on-page reminder are retired; the tools appear in the sidebar for the roles entitled to them.
- The console becomes the single access-control point for operator tooling, and tool access is attributable in the audit trail.
- `DAGSTER_GRAPHQL_URL` moves to `/dagster/graphql`; server-side run-history reads use the new path.
- Subpath hosting has known upstream rough edges (a missing favicon has been reported). Asset loading and the subscription relay are verified on the lab VM, not assumed.
- The proxy adds a request hop for tool traffic only; console and FHIR paths are unaffected.
