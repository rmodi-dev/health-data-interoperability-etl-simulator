# ADR 0004: Stage 8 auth and UI libraries

- Status: accepted
- Date: 2026-12-06
- Supersedes: the auth clause of ADR 0001 (fastapi-users + httpx-oauth)

## Context

ADR 0001 named fastapi-users for authentication. Verification showed fastapi-users entered maintenance mode (2026-02-05) with an announced successor toolkit, i.e. a dependency that is explicitly being replaced. Building the product's auth on a maintenance-mode library repeats the superseded-tooling failure this project must avoid. htmx 4.0.0 exists (2026-08-28) but is deliberately not marked npm-latest so the 2.x line remains the supported "latest"; the interface-design contracts already use 2.x `hx-*` attributes.

## Decision

- Authentication/authorisation: **Authlib** (actively maintained OAuth2/OIDC client+server) for Google/Microsoft/GitHub OIDC (discovery, state, PKCE), plus a small explicit user/session layer: argon2id password hashing (argon2-cffi), server-side opaque sessions (only sha256 stored), roles viewer/operator/admin, and an audit trail.
- UI: **htmx 2.x** vendored (the line the project marks latest), server-rendered Jinja2; htmx 4 evaluation deferred to packaging.

## Consequences

- More auth code than fastapi-users, but every piece is unit/integration-testable and no dying dependency.
- Session tokens never stored in plaintext; audit rows record register/login/logout and privileged actions.
- OIDC account linking keyed on verified email; local password optional for OIDC-only accounts.
- The console (8c) reads Dagster run state from a persistent, gitignored DAGSTER_HOME.
