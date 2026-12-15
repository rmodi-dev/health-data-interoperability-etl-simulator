# Security policy

## Scope

This is a portfolio project running on a single lab VM with **synthetic data only**. There is no real patient data, no PHI, and no production deployment. Treat it as a demonstration of security engineering, not as a hardened service.

## Supported versions

There are no releases yet. `main` is the only supported line; fixes land there.

## Reporting a vulnerability

Please use **GitHub private vulnerability reporting**: go to the repository's **Security** tab and choose **Report a vulnerability**. That opens a draft advisory visible only to the maintainer. Please do not open a public issue for a security problem.

Useful detail: what you observed, the request or steps that reproduce it, the commit you were on, and the impact you believe it has. A proof of concept against your own local instance is ideal.

This is a solo project maintained in spare time, so there is no response-time commitment. Reports are triaged as they arrive, and credit is given in the fix unless you prefer otherwise.

## In scope

- Authentication and session handling: registration, login, federated sign-in, session fixation or leakage, logout propagation.
- Authorisation: role gating on the console, the FHIR API, and the proxied Dagster and Prometheus paths.
- CSRF protection on state-changing routes.
- Audit integrity: actions that should be attributed but are not, or attribution that can be forged.
- Secret handling: anything that leaks credentials, tokens or hashes into responses, logs or the repository.
- Injection: SQL, template, header or log injection.
- Access control on the proxy: reaching an upstream without a session, or with a role that should be refused.

## Out of scope

- The content of the synthetic data. It is invented and carries no clinical meaning.
- Denial of service against the lab VM, or resource exhaustion from expensive Prometheus queries. The host is deliberately small and is not a production target.
- Findings that require physical access to the host, or the maintainer's own credentials.
- Configuration of third-party identity providers or of Tailscale itself.
- Missing headers or best-practice gaps with no demonstrable impact — worth an issue, not an advisory.

If you ever find **real** patient data anywhere in this repository or its runtime, report it immediately as critical. That would contradict the project's central claim.

## Controls in place

Passwords are hashed with argon2id. Sessions are opaque server-side tokens; only a SHA-256 is stored, and deactivating an account invalidates its sessions immediately. Federated sign-in uses Authlib with discovery, state and PKCE, and links identities on verified email. State-changing requests carry a CSRF token bound to a cookie. Credential endpoints are rate-limited per client IP. Every security-relevant action appends an audit row with the account, action, client address and UTC timestamp.

Every published port binds to loopback; remote access rides Tailscale, and public reach is Funnel in front of the application. The FHIR API and the operator tools require a console session, and the tools are additionally role-gated because neither Dagster nor Prometheus authenticates on its own.

Background: [ADR 0004](docs/adr/0004-auth-ui-libraries.md) on the auth libraries, [ADR 0005](docs/adr/0005-authenticated-public-fhir.md) on the authenticated public API, [ADR 0006](docs/adr/0006-proxied-operator-tools.md) on the gated proxy, and the [runbook](docs/runbook.md) for exposure and audit operations.
