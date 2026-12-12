# PromptFlow

### Think while AI thinks.

**PromptFlow** is an educational project that explores live instruction injection
during AI response generation, now with ChatGPT-style multi-turn conversations
and an optional real OpenAI provider.

It allows users to submit new instructions while an AI response is streaming.
Instead of modifying an in-flight model request, PromptFlow safely cancels the
existing generation, preserves its partial draft, reconstructs the context, and
starts a replacement generation.

## Current Status

<sub>Version: `0.4.0`</sub>

| Phase | Implementation | Status |
|---|---|---|
| 1 | Database, persistence, state management, recovery | Complete |
| 2 | AI generation pipeline, mock provider, SSE streaming | Complete |
| 3 | Live instructions, cancellation, replacement, manual stop | Complete |
| 4 | Browser interface | Complete |
| 5 | OpenAI Responses provider and multi-turn conversations | Complete |
| 6 | Hardening, auth, limits, backups, CI, and deployment docs | Complete (6.1) |

**185 automated offline pytest tests passing**, plus **12 Playwright Chromium
browser E2E tests** against the mock provider.

The deterministic mock provider remains the default. No test needs an API key,
and the normal suite never contacts OpenAI. A live request was attempted with the
configured key and model; OpenAI returned `credit_balance_exhausted` before any
text streamed, so successful live streaming, multi-turn, stop, and live-instruction
verification remain pending until the API account has credits. The app reports
this safely as `openai_quota_error`, and the invalid-key path reports
`openai_auth_error`.

## Key Features

- **Live Instructions:** Submit instructions while generation is running.
- **Instruction Classification:** Classifies instructions as `ADDITION`,
  `MODIFY`, `CORRECTION`, `RESTRICTION`, `REFOCUS`, or `NEW_TASK`.
- **Debounced Regeneration:** Groups rapid instructions into one replacement
  generation.
- **Safe Cancellation:** Waits for the previous worker and provider cleanup
  before restarting.
- **Context Reconstruction:** Uses the original prompt, ordered instructions,
  classifications, and the previous partial draft.
- **Draft Preservation:** Maintains the last successful answer separately from
  the current working draft.
- **Generation Fencing:** Prevents outdated workers from modifying newer task
  state.
- **Manual Stop:** Stops generation safely while preserving partial output.
- **Multi-Turn Conversations:** Persists conversations and committed turns in
  SQLite and rebuilds provider context from local history.
- **OpenAI Responses API:** Optional real provider using the official SDK and
  `client.responses.create(..., stream=True)`.
- **ChatGPT-Style UI:** Conversation sidebar, streaming Markdown, live update
  controls, stop control, refresh recovery, and a mobile drawer.
- **Safe Markdown:** Rendered by building DOM nodes with `textContent`; no
  untrusted HTML is assigned to `innerHTML`.
- **Real-Time Streaming:** Uses Server-Sent Events (SSE).
- **Persistent Storage:** Stores tasks, instructions, generations, conversations,
  and durable events in SQLite.
- **Startup Recovery:** Reconciles interrupted tasks after application restart.
- **Optional Authentication:** Operator-issued access tokens, HttpOnly sessions,
  CSRF protection, per-user ownership, and bearer-token API access.
- **Abuse and Spend Controls:** Request-body limits, per-user/process concurrency
  caps, in-memory rate limits, daily quotas, SSE connection limits, bounded
  output tokens, and context-size checks.
- **Operational Hardening:** Trusted hosts, security headers, CORS allowlist,
  request IDs, structured access logs, health probes, and SQLite backup/restore
  tooling.
- **Deterministic Testing:** Uses asynchronous event barriers to test concurrency
  and cancellation.

## How It Works

```mermaid
flowchart TD
    A[User submits prompt] --> B[Create task]
    B --> C[Start AI generation]
    C --> D[Stream response]
    D --> E{New instruction?}
    E -->|No| D
    E -->|Yes| F[Persist instruction]
    F --> G[Invalidate current generation]
    G --> H[Cancel previous worker]
    H --> I[Wait for cleanup]
    I --> J[Preserve partial draft]
    J --> K[Reconstruct context]
    K --> L[Start replacement generation]
    L --> D
    D --> M[Commit final answer]
```

A conversation is an additive layer over the same engine. Each user turn creates
a normal task. The user message is inserted in the same transaction as task
creation, and the assistant message is inserted only when a generation commits.
The next turn is reconstructed from local SQLite history; there is no remote
`previous_response_id` dependency.

## Architecture

```mermaid
flowchart TD
    A[Client] --> B[FastAPI]
    B --> C[Task Manager]
    C --> D[Generation Coordinator]
    D --> E[Context Builder]
    D --> F[AI Provider]
    C --> G[Repository]
    G --> H[(SQLite)]
    B --> I[SSE API]
    I --> J[Event Bus]
    J --> A
```

| Component | Responsibility |
|---|---|
| FastAPI | HTTP API, static frontend, and application lifecycle |
| Conversation API | Create/list/load conversations and start one task per user turn |
| Task Manager | Task operations, snapshots, conversation-linked creation |
| Generation Coordinator | Workers, cancellation, debounce, replacement, stop, history loading |
| Context Builder | Reconstructs replacement context and conversation history |
| Instruction Classifier | Deterministic instruction classification |
| Repository | Database operations, conversation persistence, generation fencing |
| Event Bus | SSE subscribers and overflow recovery |
| Mock Provider | Deterministic asynchronous streaming |
| OpenAI Provider | Optional Responses-API streaming adapter |
| Frontend | Vanilla ES-module chat interface served by FastAPI |

## Technology Stack

| Category | Technologies |
|---|---|
| Language | Python |
| Backend | FastAPI, Pydantic |
| Concurrency | asyncio |
| Database | SQLite, aiosqlite |
| Streaming | Server-Sent Events |
| Frontend | Vanilla HTML/CSS/JavaScript ES modules (no build step) |
| Configuration | pydantic-settings, `.env` |
| AI SDK | Official OpenAI Python SDK (optional, lazy import) |
| Testing | pytest, AnyIO, HTTPX; Playwright Test (Chromium browser E2E) |
| Server | Uvicorn |

## Requirements

- Python 3.11 or newer
- SQLite (included with Python)
- Node.js 20+ and npm (browser E2E tests and frontend syntax checks)
- No API key required for the default mock provider

Verified with Python **3.14.7** and Node.js **24.20.0**.

## Getting Started

### Windows (PowerShell)

```powershell
python -m venv .venv

.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Copy-Item .env.example .env

.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
```

> Use `python -m pip` rather than a bare `pip` command. This also works on
> machines where the `pip.exe` launcher is restricted by policy.

### macOS / Linux

```bash
python3 -m venv .venv

./.venv/bin/python -m pip install -r requirements.txt

cp .env.example .env

./.venv/bin/python -m uvicorn app.main:app --reload
```

### Verify Installation

| Endpoint | URL |
|---|---|
| Browser UI | http://127.0.0.1:8000/ |
| Health Check | http://127.0.0.1:8000/api/health |
| API Documentation | http://127.0.0.1:8000/docs |

Expected health response:

```json
{
  "status": "ok",
  "database": "ok",
  "provider": "mock",
  "version": "0.4.0",
  "model": "Mock provider"
}
```

When `AI_PROVIDER=openai`, the same response reports the configured model name.
The API key is never returned. SQLite database files are created automatically
under `data/`; WAL mode is enabled, so expect `promptflow.db`,
`promptflow.db-wal`, and `promptflow.db-shm`.

## Browser Interface

Open <http://127.0.0.1:8000/> after starting the server.

The frontend is served by the same FastAPI process:

- `GET /` serves `app/static/index.html`
- `/static/*` serves the vanilla CSS/JS assets (ES modules, no build step)

The interface is deliberately ChatGPT-like:

- a conversation sidebar with **New chat** and recent conversations;
- a centered message column with safe Markdown rendering and copy buttons;
- a composer that switches from **Send** to **Update response** while an answer
  is streaming;
- live instruction updates shown inside the active turn;
- a **Stop generating** control that reports `CANCELLING` until cleanup finishes;
- refresh recovery through the stored conversation ID and backend history;
- a mobile drawer, keyboard-accessible controls, and reduced-motion support.

Typical flow:

1. Type a message and press Enter (or click **Send**). If no conversation is
   open, the UI creates one with `POST /api/conversations`, then calls
   `POST /api/conversations/{id}/messages`; the backend returns HTTP 202.
2. The UI loads the authoritative task snapshot (`GET /api/tasks/{task_id}`) and
   opens the existing `EventSource` stream
   (`GET /api/tasks/{task_id}/events`).
3. While generation is active, type another instruction and submit. The UI sends
   a unique `client_instruction_id` with
   `POST /api/tasks/{task_id}/instructions` and switches to instruction mode.
4. If the backend classifies the instruction as `NEW_TASK`, the UI shows an
   explicit advisory and a **Start a new chat** action; it does not silently
   create a new task in the current conversation.
5. Click **Stop generating** to request a manual stop
   (`POST /api/tasks/{task_id}/stop`). The UI shows `CANCELLING` until the
   authoritative snapshot/SSE state becomes `STOPPED`.
6. After a turn is terminal, the next composer submission starts a new task in
   the same conversation with prior committed turns as context.

Snapshot/SSE handling rules used by the UI:

- The task snapshot is authoritative. The UI replaces local task state from
  snapshots.
- The SSE endpoint sends a `snapshot` event first, then live events. Heartbeat
  comments are ignored.
- `token_delta` events are applied only when the event's generation version
  matches the currently displayed draft generation and
  `offset == current draft length`; otherwise the UI refetches the snapshot.
- Token deltas are appended to the working draft only (never the committed
  answer) and are not treated as durable history.
- On `resync_required`, EventSource reconnect/error recovery, or version/offset
  mismatch, the UI reconciles by fetching a fresh snapshot.
- EventSource disconnect does not cancel generation. Refresh restores the last
  selected conversation ID from `sessionStorage`, then reloads its backend
  history and active task snapshot; it does not replay missed live token history
  (no Last-Event-ID replay).
- Markdown is rendered by building DOM nodes with `textContent`. The frontend
  never assigns untrusted model or user text to `innerHTML`.

## Configuration

Configure the application through environment variables or `.env`. See
`.env.example`.

| Variable | Default | Description |
|---|---|---|
| `AI_PROVIDER` | `mock` | `mock` or `openai` |
| `OPENAI_API_KEY` | Empty | Backend-only secret; required only for `openai` |
| `OPENAI_MODEL` | Empty | Configurable model name; required only for `openai` |
| `OPENAI_TIMEOUT_SECONDS` | `120` | OpenAI request/stream timeout |
| `OPENAI_MAX_OUTPUT_TOKENS` | `2048` | Bounded OpenAI output-token cap |
| `CONVERSATION_HISTORY_LIMIT` | `20` | Max prior committed messages included as context |
| `MOCK_STREAM_DELAY_MS` | `40` | Delay between mock chunks |
| `MOCK_STREAM_CHUNK_CHARS` | `24` | Characters per mock chunk |
| `MOCK_INITIAL_DELAY_MS` | `0` | Initial streaming delay |
| `MOCK_FAILURE_AFTER_CHUNKS` | Empty | Optional mock failure point (`0` = before first chunk) |
| `DATABASE_PATH` | `./data/promptflow.db` | SQLite database location |
| `INSTRUCTION_DEBOUNCE_MS` | `250` | Instruction debounce window |
| `CHECKPOINT_INTERVAL_MS` | `500` | Draft checkpoint interval |
| `MAX_PROMPT_CHARS` | `12000` | Maximum prompt length |
| `MAX_INSTRUCTION_CHARS` | `6000` | Maximum instruction length |
| `MAX_CONTEXT_CHARS` | `120000` | Reject oversized reconstructed provider context |
| `MAX_INSTRUCTIONS_PER_TASK` | `100` | Maximum instructions per task |
| `PROVIDER_TIMEOUT_SECONDS` | `120` | Provider timeout |
| `CANCELLATION_TIMEOUT_SECONDS` | `5` | Cancellation cleanup timeout |
| `SSE_QUEUE_SIZE` | `256` | Per-subscriber event queue size |
| `SSE_HEARTBEAT_SECONDS` | `15` | SSE heartbeat interval |
| `ENVIRONMENT` | `development` | `development`, `test`, or `production` |
| `AUTH_REQUIRED` | `false` | Require authentication (mandatory in production) |
| `AUTH_TOKENS` | Empty | JSON object mapping user IDs to access tokens |
| `AUTH_SESSION_TTL_SECONDS` | `28800` | Session lifetime |
| `AUTH_COOKIE_SECURE` | `false` | Secure cookie flag (mandatory in production) |
| `AUTH_COOKIE_NAME` | `promptflow_session` | Session cookie name |
| `TRUSTED_HOSTS` | localhost/testserver | JSON list of accepted `Host` values |
| `CORS_ALLOWED_ORIGINS` | Empty | JSON list of exact browser origins |
| `HTTPS_ONLY` | `false` | Emit HSTS and require HTTPS deployment |
| `ENABLE_DOCS` | `true` | Serve `/docs`, `/redoc`, and `/openapi.json` |
| `MAX_REQUEST_BODY_BYTES` | `262144` | Pre-parse request-body limit |
| `MAX_CONCURRENT_GENERATIONS` | `8` | Process-wide provider-call cap |
| `MAX_ACTIVE_GENERATIONS_PER_USER` | `4` | Per-user active-generation cap |
| `MAX_SSE_CONNECTIONS_PER_USER` | `8` | Per-user concurrent SSE cap |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | In-memory rate-limit window |
| `RATE_LIMIT_GENERATION_REQUESTS` | `20` | Generation starts per user/window |
| `RATE_LIMIT_INSTRUCTION_REQUESTS` | `60` | Instructions/stops per user/window |
| `RATE_LIMIT_CONVERSATION_REQUESTS` | `30` | Conversation creates per user/window |
| `RATE_LIMIT_AUTH_ATTEMPTS` | `10` | Login attempts per client/window |
| `GENERATION_QUOTA_PER_DAY` | `500` | Daily generation starts per user |

Starting with `AI_PROVIDER=openai` without a key or model fails at startup with a
clear configuration error. Keys are never sent to the frontend, logged, or stored
in SQLite. `.env` is git-ignored; only placeholder values appear in
`.env.example`.

Production startup requires `AUTH_REQUIRED=true`, at least one valid
`AUTH_TOKENS` entry, `AUTH_COOKIE_SECURE=true`, and non-wildcard trusted
hosts/CORS settings. See [docs/security.md](docs/security.md) and
[docs/deployment.md](docs/deployment.md).

### Enabling Authentication

```dotenv
ENVIRONMENT=production
AUTH_REQUIRED=true
AUTH_TOKENS={"owner":"<a random token of at least 24 characters>"}
AUTH_COOKIE_SECURE=true
HTTPS_ONLY=true
TRUSTED_HOSTS=["promptflow.example.com"]
```

The browser shows a sign-in screen and receives an HttpOnly session cookie. API
clients can instead send `Authorization: Bearer <token>`. Browser writes using a
session cookie require the CSRF header returned by `/api/auth/status` or login.
In-memory sessions and limits are single-process and reset on restart.

## API Reference

Authentication endpoints and protected resource endpoints:

| Method | Endpoint | Description |
|---|---|---|
| `POST` | `/api/auth/login` | Exchange an access token for a session cookie |
| `GET` | `/api/auth/status` | Session status and CSRF token |
| `POST` | `/api/auth/logout` | Invalidate the current session |
| `GET` | `/api/health` | Process and database health; provider and model label, never secrets |
| `GET` | `/api/health/live` | Minimal liveness probe |
| `GET` | `/api/health/ready` | Minimal SQLite readiness probe |
| `POST` | `/api/conversations` | Create an empty conversation; returns **201** |
| `GET` | `/api/conversations` | List conversations, most recently updated first |
| `GET` | `/api/conversations/{conversation_id}` | Conversation summary, stored messages, active task ID and snapshot |
| `POST` | `/api/conversations/{conversation_id}/messages` | Persist a user message and create a task; **409** if a generation is active |
| `POST` | `/api/tasks` | Create a standalone task and start generation (legacy path); returns **202** |
| `GET` | `/api/tasks/{task_id}` | Retrieve the authoritative task snapshot |
| `POST` | `/api/tasks/{task_id}/instructions` | Submit a live instruction; returns **202** without waiting for replacement |
| `POST` | `/api/tasks/{task_id}/stop` | Stop an active generation; `CANCELLING` until cleanup finishes |
| `GET` | `/api/tasks/{task_id}/events` | Subscribe to SSE events |

When `AUTH_REQUIRED=true`, all task/conversation/SSE endpoints require a valid
session cookie or bearer token and enforce per-user ownership. A cross-user
request returns `404`.

### Create a Conversation and Send a Message

```powershell
$conversation = Invoke-RestMethod -Method Post `
  -Uri http://127.0.0.1:8000/api/conversations `
  -ContentType 'application/json' `
  -Body '{}'

$turn = Invoke-RestMethod -Method Post `
  -Uri "http://127.0.0.1:8000/api/conversations/$($conversation.id)/messages" `
  -ContentType 'application/json' `
  -Body '{"prompt":"Explain event loops in one paragraph."}'
$turn
```

```json
{"conversation_id":"...","task_id":"...","status":"GENERATING","generation_version":1}
```

`GET /api/conversations/{id}` returns committed history plus the active task
snapshot. Sending another message while that task is active returns **409**;
send a live instruction to the task instead. Sending the next message after the
task is terminal starts a new task in the same conversation, with prior
committed turns supplied as provider context.

### Create a Standalone Task

```http
POST /api/tasks
Content-Type: application/json
```

```json
{
  "prompt": "Explain event loops in one paragraph."
}
```

This path is still supported for callers that do not use conversations.

### Submit a Live Instruction

```http
POST /api/tasks/{task_id}/instructions
Content-Type: application/json
```

```json
{
  "content": "Explain it using simple English.",
  "client_instruction_id": "ui-1"
}
```

Use `client_instruction_id` to make retries idempotent. The response includes the
persisted kind, sequence number, and next generation version. `NEW_TASK` does not
silently rewrite the current task. It is persisted and reported with
`requires_new_task: true`; the API message tells the client to create a separate
task, and the original prompt remains immutable.

### Stop Generation

```http
POST /api/tasks/{task_id}/stop
```

A stop request returns `CANCELLING`. The task becomes `STOPPED` only after
provider cleanup and the worker have terminated. A repeated stop is idempotent
and returns `changed: false`. The latest partial draft remains visible through
`working_draft` and `working_draft_generation_version`.

### Instruction Classification

| Type | Meaning |
|---|---|
| `ADDITION` | Introduces new requirements |
| `MODIFY` | Changes an existing requirement |
| `CORRECTION` | Corrects information |
| `RESTRICTION` | Adds a limitation |
| `REFOCUS` | Changes the main focus |
| `NEW_TASK` | Requests an unrelated task |

Classification is deterministic metadata. It does not rewrite or discard the
user's instruction.

## SSE Events

The SSE endpoint provides real-time updates.

| Event | Purpose |
|---|---|
| `snapshot` | Initial task state |
| `generation_started` | Generation begins |
| `token_delta` | New response text |
| `checkpoint` | Draft checkpoint |
| `instruction_accepted` | Instruction persisted |
| `generation_invalidated` | Previous generation invalidated |
| `draft_preserved` | Partial draft retained |
| `context_updated` | Replacement context prepared |
| `generation_restarted` | Replacement generation created |
| `generation_completed` | Final answer committed |
| `generation_cancelled` | Generation cancelled |
| `task_stopped` | Task stopped |
| `resync_required` | Client should fetch a fresh snapshot |

### Replacement Event Sequence

```text
instruction_accepted
        |
generation_invalidated
        |
draft_preserved
        |
context_updated
        |
generation_restarted
        |
generation_started
        |
token_delta / checkpoint
        |
generation_completed
```

A manual stop publishes `generation_invalidated`, then after cleanup
`generation_cancelled`, `draft_preserved`, `task_stopped`, and `status: STOPPED`.
If cleanup exceeds `CANCELLATION_TIMEOUT_SECONDS`, an `error` event with
`code: cancellation_timeout` is sent and the task remains truthfully
`CANCELLING` until cleanup resolves.

SSE uses snapshot-based recovery. Token deltas and checkpoints are not persisted
for replay. The frontend applies a `token_delta` only when its generation version
matches the displayed draft and its offset equals the current buffered length;
otherwise it fetches a fresh snapshot.

## Engineering Guarantees

- **Version Fencing:** Every generation has a version. Stale generations cannot
  overwrite newer state.
- **Single Worker:** Only one active generation worker per task.
- **Safe Replacement:** A replacement waits for previous worker cleanup.
- **Atomic Persistence:** Database transactions protect instruction acceptance,
  checkpoints, and terminal state changes.
- **Draft Integrity:** Cancelled or failed generations do not destroy the last
  committed answer.
- **Idempotency:** Duplicate instructions and stop requests are handled safely.
- **Instructions Are Data:** Exact instruction text and deterministic
  classification are committed before HTTP 202. In-flight requests are never
  mutated.
- **Truthful Manual Stop:** Stop intent commits before the response; `STOPPED` is
  claimed only after cleanup.
- **Bounded SSE Queues:** Slow subscribers trigger resynchronization instead of
  unbounded memory growth.
- **Snapshot-First Streaming:** Token deltas are live-only; overflow and
  reconnects recover from the authoritative snapshot.
- **Disconnect Safety:** Disconnecting an SSE client does not cancel generation.
- **Transactional Migrations:** Schema changes and `user_version` commit
  together; migration 2 is additive and tolerant of pre-existing tasks.
- **Startup Recovery:** Active tasks are reconciled from SQLite before serving
  traffic.
- **Deterministic Tests:** Concurrency tests use `asyncio.Event` barriers rather
  than arbitrary sleeps.
- **Conversations Are a Durable Layer:** Each user turn creates a normal task.
  The assistant row is inserted inside the same fenced commit transaction, so
  history cannot claim an answer that failed to commit.
- **Local Context Reconstruction:** The last configured committed messages
  (excluding the active task) are supplied to the provider. No remote
  `previous_response_id` is used.
- **One Active Generation per Conversation:** A second message while a task is
  active returns **409**; live changes go through the instruction endpoint.
- **OpenAI Is an Adapter:** `OpenAIProvider` uses `AsyncOpenAI` and
  `responses.create(..., stream=True)`, maps SDK failures to safe
  `ProviderError` codes, propagates cancellation, and closes the stream in
  `finally`. The SDK is imported only when selected.
- **API Key Stays Backend-Only:** No key field, no key in HTML/JS, and no key in
  responses or logs.
- **Build-Free Frontend:** Vanilla ES modules are served by FastAPI. Safe
  Markdown is rendered with DOM nodes and `textContent`.

## Project Structure

```text
app/
  main.py                  app factory, lifespan, provider/coordinator wiring
  config.py                validated settings
  api/health.py            health endpoint (provider + model label)
  api/tasks.py             create/snapshot/instruction/stop endpoints
  api/conversations.py     create/list/load conversations, send a message
  api/auth.py              login, status, logout, and session cookie lifecycle
  api/events.py            SSE endpoint and frame generator
  security/auth.py         access tokens, sessions, CSRF, principals
  security/rate_limit.py   in-process fixed-window limiter
  security/limits.py       request, concurrency, and quota admission
  middleware.py            body limits, request IDs, headers, access logs
  core/state.py            lifecycle enums and transition tables
  core/errors.py           domain exceptions
  core/clock.py            UTC timestamps
  core/event_types.py      durable and live event names
  core/event_bus.py        bounded SSE fan-out and overflow resync
  core/task_manager.py     task use cases and snapshot assembly
  core/generation_coordinator.py  workers, debounce, replacement, stop, fencing
  core/context_builder.py  provider request from persisted state and history
  core/instruction_classifier.py deterministic instruction metadata
  services/ai_provider.py  provider protocol and request/error types
  services/mock_provider.py deterministic test provider
  services/openai_provider.py OpenAI Responses API adapter (lazy import)
  services/factory.py      provider selection and key/model validation
  database/connection.py   aiosqlite lifecycle and cancellation-safe transactions
  database/migrations.py   transactional migrations (v1–v4)
  database/schema.sql      schema (migration 1)
  database/schema_v2.sql   conversations/messages + tasks.conversation_id (v2)
  database/schema_v3.sql   one active generation per conversation (v3)
  database/schema_v4.sql   owner_id columns and indexes (v4)
  database/backup.py       validated SQLite backup/restore helpers
  database/records.py      typed row records
  database/repository.py   all SQL and conversation/message persistence
  schemas/task.py          request/response models and size checks
  schemas/auth.py          authentication request/response models
scripts/backup_db.py       CLI backup entry point
scripts/restore_db.py      CLI restore entry point
  static/                  vanilla HTML/CSS/ES-module chat UI
e2e/
  server.py                isolated mock-provider server for Playwright
  global-setup.js          starts/stops both temporary servers and cleans up
  tests/                   browser workflows and shared helpers
playwright.config.js       global setup + Chromium project
package.json               Playwright scripts and dev dependency
package-lock.json          locked Node dependency tree
tests/
  unit/                    state, config, validation, events, providers, classifier
  api/                     health, tasks, conversations, static UI contracts
  integration/             repository, migrations, recovery, generation/SSE,
                           live instruction replacement and stop races
docs/architecture.md       component design, state table, fencing/recovery, SSE,
                           conversations, OpenAI provider, frontend
docs/live-instruction-flow.md  replacement/stop sequence, context, conversations
docs/security.md           auth, ownership, limits, headers, limitations
docs/deployment.md         production, proxy, monitoring, backup/restore
docs/testing.md            coverage and traceability
.github/workflows/ci.yml   backend, browser, and dependency CI
.github/dependabot.yml     weekly dependency updates
SECURITY.md                vulnerability reporting and scope
CONTRIBUTING.md            development and review expectations
LICENSE                    MIT license
.env.example
.gitignore
requirements.txt
requirements-dev.txt
README.md
```

## Running Tests

### Backend and static checks

```powershell
.\.venv\Scripts\python.exe -m ruff check .
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pip_audit -r requirements.txt
.\.venv\Scripts\python.exe -m compileall -q app tests e2e
node --check app/static/app.js
node --check app/static/js/api.js
node --check app/static/js/events.js
node --check app/static/js/ui.js
node --check app/static/js/render.js
node --check app/static/js/state.js
```

The pytest suite uses temporary SQLite files and anyio's asyncio backend. It never
contacts a real AI provider and needs no credentials. The OpenAI provider is
tested with a fake SDK client, so request handling, error mapping, cancellation,
and cleanup are covered without network access.

Backend/static coverage includes:

- State transitions and validation
- Database migrations and recovery
- Generation and streaming
- Instruction classification
- Cancellation and replacement
- Debouncing and idempotency
- Manual stop and race conditions
- SSE ordering and queue overflow
- Conversation persistence, history context, and active-turn rules
- Session auth, CSRF, bearer access, cross-user authorization, and expiry
- Per-user active limits, process concurrency, daily quotas, and SSE caps
- Pre-parse body limits, trusted hosts, security headers, and production checks
- SQLite backup validation, overwrite protection, and restore snapshots
- OpenAI provider request shape, streaming, and safe errors
- Static UI contracts and safe rendering

### Browser E2E

```powershell
npm install
npx playwright install chromium
npm run test:e2e
```

The Playwright suite uses the bundled Chromium browser and starts three isolated
Uvicorn servers with the mock provider and temporary SQLite databases under
ignored `e2e/.tmp/`. It needs no OpenAI key or network after the one-time browser
download. The normal server uses a deliberately slow stream so progressive
tokens, live instruction replacement, stop, and refresh-during-generation are
observable; the failure server fails a conversation's first turn after two
chunks, then streams the next turn normally so recovery is verified; the auth
server requires an access token and exercises the browser sign-in/sign-out flow.
The setup teardown stops all servers and removes the temporary databases.

The **12 browser tests** cover:

- conversation creation and sidebar entry
- progressive streaming and the final answer
- multi-turn ordering and reopening a conversation
- live instruction replacement
- stop with a partial draft and later recovery
- refresh during active generation and after completion
- sidebar ordering and navigation
- safe provider failure and recovery on the next turn
- browser login, authenticated API use, session refresh, and logout
- desktop layout and the 390px mobile drawer/overflow

Tests wait for API state, SSE-driven DOM updates, and text growth rather than
fixed sleeps. A live OpenAI response remains pending because the configured API
account has no credits; the app correctly records that condition as
`openai_quota_error`.

See:
- `docs/testing.md`
- `docs/architecture.md`
- `docs/live-instruction-flow.md`

## Known Limitations

- Single-process architecture; do not run multiple Uvicorn workers.
- SQLite is intended for a single host, not horizontal scaling or a network
  filesystem.
- Authentication is operator-issued access tokens. There is no registration,
  password login, MFA, RBAC, admin console, or per-user provider key management.
- Sessions, rate limits, and quotas are in process memory. A restart signs users
  out and resets counters; they are not shared between workers or replicas.
- Rows created before auth was added are owned by `local` and are hidden from
  authenticated users unless migrated deliberately.
- No persistent security audit log and no automated backup scheduler. Backups
  created by the project are not encrypted.
- No vector search, embeddings, RAG, or multi-agent workflows.
- No `Last-Event-ID` replay; reconnect using the task snapshot.
- Token deltas can be missing after reconnect until the next checkpoint or the
  final completion; the committed answer remains authoritative.
- Instruction classification uses deterministic heuristics, not an LLM.
  `NEW_TASK` only adds an explicit advisory response rather than creating a task.
- Provider cancellation is cooperative. A cleanup timeout leaves the task in
  `CANCELLING` and prevents replacement until cleanup finishes.
- Failed replacements are not restarted automatically; submit another
  instruction to resume from the retained draft/committed answer.
- The OpenAI adapter is implemented and covered with a fake SDK client. Live
  requests were attempted with the configured key and model, but the account has
  no credits (`credit_balance_exhausted`), so successful streaming and multi-turn
  live verification remain pending. Use a small `OPENAI_MAX_OUTPUT_TOKENS` when
  credits are available. On Python 3.14, `openai==2.54.0` is verified; `1.93.0`
  and `1.109.1` fail while parsing streamed Responses events.
- Browser E2E is Chromium-only, runs one worker against the mock provider, and
  does not cover live OpenAI streaming, visual regression, or accessibility
  auditing. Provider failures are surfaced as transient toasts; failed turns
  persist only the user message.
- PromptFlow has not been validated against live OpenAI streaming, multi-turn,
  stop, or live-instruction flows because the configured account has no credits.
  Mock-mode and fake-SDK coverage is complete, but live-provider production
  readiness remains conditional on a funded validation run.
- Conversation context is limited to the most recent
  `CONVERSATION_HISTORY_LIMIT` committed messages. Older turns remain stored and
  visible but are not sent to the provider.
- Assistant history is added only when a generation commits. A failed, cancelled,
  or stopped turn leaves its user message in history but no assistant message;
  the preserved partial draft remains available through the task snapshot.
- SQLite files stored in OneDrive may experience synchronization-related locking
  issues. Use a local, non-synced `DATABASE_PATH` if needed.

## Roadmap

- [x] Phase 1 — Persistence and state management
- [x] Phase 2 — Generation pipeline and SSE streaming
- [x] Phase 3 — Live instruction replacement and safe cancellation
- [x] Phase 4 — Browser-based interface
- [x] Phase 5 — OpenAI Responses provider and multi-turn conversations
- [x] Phase 6.1 — Security hardening, limits, backups, CI, and deployment docs
- [ ] Optional next: live-provider validation, shared coordination for multiple
  workers, and a persistent audit/metrics backend

## License

MIT; see [LICENSE](LICENSE). The repository did not contain a license file or
copyright metadata before Phase 6.1. MIT was selected explicitly to allow public
use and contribution. If this project is intended to remain proprietary, replace
the license before publishing it or accepting outside contributions.
