# Security Model

PromptFlow is a single-process FastAPI application backed by SQLite. It is
designed to be exposed safely behind a TLS reverse proxy with one Uvicorn worker.
The controls below reduce the risk of unauthorized access, abusive usage, and
common web attacks; they do not turn the application into a general-purpose
multi-tenant identity platform.

## Authentication

Authentication is optional in development and mandatory in production.

- `AUTH_REQUIRED=true` enables authentication.
- `AUTH_TOKENS` is a JSON object mapping user IDs to access tokens, for example
  `{"alice":"<random token>","bob":"<random token>"}`.
- Tokens must be at least 24 characters. Generate them with
  `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
- Tokens are compared in constant time against every configured token.
- The browser exchanges a token at `POST /api/auth/login` for an opaque,
  HttpOnly session cookie (`SameSite=Lax`, `Secure` in production).
- API clients may use `Authorization: Bearer <token>` directly.
- Sessions are stored in process memory and expire after
  `AUTH_SESSION_TTL_SECONDS` (default 8 hours). Restarting the process signs
  everyone out.
- `POST /api/auth/logout` invalidates the current session.
- The access token is never written to the frontend, logs, SQLite, or the health
  endpoint. The login input is a password field and is not persisted.

Session cookie requests that change state must include the per-session CSRF token
in the `X-CSRF-Token` header. The token is returned by `GET /api/auth/status` and
the login response. Bearer-token requests do not need CSRF because the browser
does not attach bearer credentials automatically.

### Ownership

Every conversation and task stores an `owner_id`. All reads, snapshots,
instructions, stop requests, conversation messages, and SSE subscriptions are
filtered by the authenticated user. Cross-user access returns `404` so that a
caller cannot distinguish "not found" from "not yours."

Rows created before ownership was introduced are migrated with
`owner_id='local'`. When authentication is enabled, those rows are not visible to
authenticated users. Export or migrate them deliberately if they must be kept.

## Rate Limits and Spend Controls

All counters are in memory and reset when the process restarts. This is an
intentional fit for the single-process deployment model, not a distributed
limiter.

| Control | Default | Scope |
|---|---|---|
| Generation requests | 20 / 60s | per user |
| Instruction requests | 60 / 60s | per user |
| Stop requests | 60 / 60s | per user |
| Conversation creation | 30 / 60s | per user |
| Login attempts | 10 / 60s | per client address |
| Daily generations | 500 | per user |
| Active generations | 4 | per user |
| Active generations | 8 | process |
| Concurrent provider calls | 8 | process semaphore |
| SSE connections | 8 | per user |

`OPENAI_MAX_OUTPUT_TOKENS` defaults to `2048` and is validated as a bounded
integer. `MAX_CONTEXT_CHARS` rejects oversized reconstructed context before a
provider call. `PROVIDER_TIMEOUT_SECONDS` bounds a single generation. These are
guardrails, not a billing guarantee; use provider-side budgets and alerts as the
authoritative spend control.

Rate-limited responses use `429` with `Retry-After` where available. Exceeding an
active-generation limit or the daily quota is also reported as `429`.

## Request and Browser Hardening

- `MAX_REQUEST_BODY_BYTES` (default 256 KiB) is checked from `Content-Length` and
  enforced while reading chunked bodies, before JSON parsing.
- `TrustedHostMiddleware` validates the `Host` header against `TRUSTED_HOSTS`.
- CORS is disabled unless `CORS_ALLOWED_ORIGINS` lists exact origins. Wildcards
  are rejected in production.
- Responses include `X-Content-Type-Options`, `X-Frame-Options: DENY`,
  `Referrer-Policy: no-referrer`, `Permissions-Policy`, and a restrictive
  Content-Security-Policy.
- HSTS is emitted when `HTTPS_ONLY=true`.
- OpenAPI docs can be disabled with `ENABLE_DOCS=false`.
- Every response carries an `X-Request-ID`; request logs include the ID, method,
  path, status, and duration without query strings, bodies, prompts, or tokens.
- User and model text is rendered with DOM `textContent`, never `innerHTML`.
- SQL uses parameterized statements.

## Production Requirements

Production startup refuses to run unless:

- `ENVIRONMENT=production`
- `AUTH_REQUIRED=true`
- at least one valid `AUTH_TOKENS` entry exists
- `AUTH_COOKIE_SECURE=true`
- `TRUSTED_HOSTS` contains no `*`
- `CORS_ALLOWED_ORIGINS` contains no `*`

Set `TRUSTED_HOSTS` to the actual public hostname and bind Uvicorn to loopback
behind the reverse proxy. Terminate TLS at the proxy, forward only trusted proxy
headers, and set `HTTPS_ONLY=true`. See [deployment.md](deployment.md).

## Known Security Limitations

- There is no user registration, password login, MFA, RBAC, admin console, or
  per-user key management. Access tokens are operator-issued shared secrets.
- In-memory sessions, rate limits, and quotas disappear on restart and are not
  shared across workers or replicas.
- Sessions are not persisted, so a restart signs users out.
- Rate limiting by client address can be shared behind a proxy or NAT; configure
  proxy headers carefully and consider edge rate limiting as well.
- No persistent security audit log is provided. Application logs are
  operational logs, not tamper-evident audit records.
- Backups are not encrypted by this project. Protect them with filesystem
  permissions and encrypt them at rest if they leave the host.
- There is no automated backup scheduler. Run backups from cron/systemd or your
  hosting platform and test restoration.
- SQLite on a network filesystem or a sync client is unsupported for production.
- The CSP and headers are defense in depth, not a substitute for a reviewed
  reverse-proxy configuration.

Report vulnerabilities privately as described in [SECURITY.md](../SECURITY.md).
