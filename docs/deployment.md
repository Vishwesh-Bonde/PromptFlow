# Deployment

PromptFlow is supported as a single Uvicorn worker on a host with local,
non-synced disk storage for SQLite. Multiple workers or replicas are not
supported because sessions, rate limits, generation workers, SSE fan-out, and
locks are process-local.

## 1. Install and Configure

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
```

Create a production `.env` or service environment with at least:

```dotenv
ENVIRONMENT=production
AI_PROVIDER=openai
OPENAI_API_KEY=<secret>
OPENAI_MODEL=<model>
OPENAI_MAX_OUTPUT_TOKENS=2048

DATABASE_PATH=/var/lib/promptflow/promptflow.db

AUTH_REQUIRED=true
AUTH_TOKENS={"owner":"<random token, at least 24 characters>"}
AUTH_COOKIE_SECURE=true
HTTPS_ONLY=true
ENABLE_DOCS=false

TRUSTED_HOSTS=["promptflow.example.com"]
CORS_ALLOWED_ORIGINS=[]
```

Generate an access token with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Do not put real tokens or API keys in source control. The application refuses to
start in production if authentication is disabled, cookie security is off, or a
wildcard host/CORS entry is configured.

## 2. Run One Worker

Bind the application to loopback and put a TLS reverse proxy in front of it:

```bash
python -m uvicorn app.main:app \
  --host 127.0.0.1 \
  --port 8000 \
  --workers 1 \
  --proxy-headers \
  --forwarded-allow-ips=127.0.0.1
```

The proxy must preserve `Host`, set the correct forwarded scheme/address, and
must not forward arbitrary client-supplied forwarding headers. Only enable proxy
headers when the application is actually behind a trusted proxy.

### systemd example

```ini
[Unit]
Description=PromptFlow
After=network.target

[Service]
User=promptflow
Group=promptflow
WorkingDirectory=/opt/promptflow
EnvironmentFile=/etc/promptflow.env
ExecStart=/opt/promptflow/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1 --proxy-headers --forwarded-allow-ips=127.0.0.1
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
```

### Caddy example

```caddyfile
promptflow.example.com {
    encode zstd gzip
    reverse_proxy 127.0.0.1:8000
}
```

Caddy provisions TLS by default. If you use Nginx, also set a request-body limit
such as `client_max_body_size 256k;` and keep the application's own
`MAX_REQUEST_BODY_BYTES` setting.

## 3. Health and Monitoring

| Endpoint | Purpose |
|---|---|
| `GET /api/health/live` | process liveness |
| `GET /api/health/ready` | SQLite readiness |
| `GET /api/health` | provider/model/version summary; keep restricted if desired |

Use the minimal live/ready endpoints for load balancers. Application logs are
key/value records and include a request ID (`X-Request-ID`) without prompts,
secrets, query strings, or request bodies. Collect stdout/stderr with the service
manager or platform log collector.

There is no built-in metrics or alerting stack. Monitor at least:

- readiness failures and process restarts;
- `429` rates and provider quota/auth errors;
- response latency and generation failures in application logs;
- database size, disk space, and backup success;
- provider-side spend and budget alerts.

## 4. Backups and Restore

Use the online SQLite backup API while the application is running:

```bash
python scripts/backup_db.py --database /var/lib/promptflow/promptflow.db
```

This creates a timestamped database under `/var/lib/promptflow/backups/` and
runs `PRAGMA integrity_check` on the copy. Store backups off the host with
restricted permissions and encryption appropriate for your data.

Restore only after stopping the application:

```bash
sudo systemctl stop promptflow
python scripts/restore_db.py /path/to/backup.db \
  --database /var/lib/promptflow/promptflow.db --force
sudo systemctl start promptflow
```

The restore helper validates the backup and, by default, creates a pre-restore
snapshot of the existing database. Test the restore path periodically; a backup
that has never been restored is not a verified backup.

## 5. Upgrades

1. Stop traffic or drain the proxy.
2. Take a backup.
3. Install the new code and dependencies.
4. Start the application; migrations run transactionally at startup.
5. Check `/api/health/ready`, logs, and a small authenticated request.
6. Re-enable traffic.

Never run two application processes against the same SQLite database for normal
operation.

## Docker

The project does not require containers. If you containerize it, use one
container, mount SQLite on a local volume (not a network filesystem), persist the
data directory, and terminate TLS at a trusted proxy. Do not scale the service
horizontally without replacing the process-local coordination and rate limits
with shared implementations.

## Live Provider Validation

Mock-mode deployment and browser E2E are fully verified offline. OpenAI streaming,
multi-turn, stop, and live-instruction behavior could not be validated end to end
because the configured account returned `credit_balance_exhausted` before any
text streamed. Treat live-provider behavior as unverified until a funded account
is used with a small output-token cap. The adapter maps that condition to
`openai_quota_error`; it is not evidence of successful live streaming.
