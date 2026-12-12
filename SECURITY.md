# Security Policy

## Supported Versions

Only the latest `main` branch is supported. PromptFlow is an educational
application, not a managed service.

## Reporting a Vulnerability

Please do not open a public issue containing exploit details, credentials, or
private data.

Use GitHub's **private vulnerability reporting** for
`Vishwesh-Bonde/PromptFlow` if it is enabled. If it is not available, contact the
maintainer through the contact method on their GitHub profile and ask for a
private channel before sharing details.

Include:

- affected version or commit;
- a minimal reproduction;
- impact and required preconditions;
- whether authentication is enabled;
- any suggested mitigation.

Do not test against systems you do not own or have permission to test.

## Scope

In scope:

- authentication/session/CSRF bypass;
- cross-user data access;
- SQL injection and unsafe rendering;
- denial of service through request size, SSE connections, generation abuse, or
  rate-limit bypasses;
- secret exposure in API responses, logs, or the frontend;
- dependency vulnerabilities.

Out of scope:

- findings that require control of the host, database file, environment, or
  reverse proxy;
- missing MFA/admin roles/audit logging already documented as limitations;
- provider-side billing or account issues;
- vulnerabilities in unsupported deployments with multiple workers/replicas or
  SQLite on a network filesystem.

## Operational Security

See [docs/security.md](docs/security.md) for the authentication model, limits,
production checks, and known limitations, and
[docs/deployment.md](docs/deployment.md) for backup, monitoring, and reverse-proxy
guidance.
