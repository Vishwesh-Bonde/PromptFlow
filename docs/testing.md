# Testing Notes

## Commands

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

### Browser end-to-end tests

```powershell
npm install
npx playwright install chromium
npm run test:e2e

node --check playwright.config.js
node --check e2e/global-setup.js
node --check e2e/auth-config.js
node --check e2e/tests/helpers.js
node --check e2e/tests/promptflow.spec.js
node --check e2e/tests/auth.spec.js
```

The pytest suite runs entirely offline against temporary SQLite databases. Async
tests use anyio's first-party pytest plugin restricted to asyncio. The Playwright
suite also runs offline against the mock provider and temporary SQLite databases;
after the one-time Chromium download it needs no network, API key, or paid
service.

The pytest suite and browser E2E construct only `MockAIProvider`. The OpenAI
adapter is covered by unit tests that inject a fake SDK client, so request shape,
stream handling, error mapping, cancellation, and cleanup are verified without
importing credentials or touching the network. A live OpenAI request is **not**
part of the suite. It was attempted manually with the configured key and model,
but the account returned `credit_balance_exhausted` before any text streamed; the
app recorded the safe `openai_quota_error`.

## Current coverage (185 pytest + 12 browser E2E)

| Area | File | Tests | What is verified |
|---|---|---|---|
| Lifecycle | `tests/unit/test_state.py` | 16 | transition tables, active/terminal sets, valid/invalid transitions, generation terminal rules |
| Configuration | `tests/unit/test_config.py` | 12 | mock defaults, env overrides, bounded values including instruction cap, provider validation, secret masking, directory creation |
| Request validation | `tests/unit/test_schemas.py` | 8 | blank input, whitespace preservation, extra fields, size-limit errors that do not echo text |
| Event bus | `tests/unit/test_event_bus.py` | 4 | independent subscriber queues, slow-subscriber overflow/resync, unsubscribe isolation, sequence advancement |
| Mock provider | `tests/unit/test_mock_provider.py` | 3 | deterministic chunk order/content, failure after N chunks, cancellation at an event barrier |
| Provider factory | `tests/unit/test_provider_factory.py` | 4 | mock construction, OpenAI key/model validation, lazy SDK import, clear configuration errors |
| OpenAI provider | `tests/unit/test_openai_provider.py` | 14 | Responses API request shape, history conversion, delta streaming, completed/empty output, cancellation propagation, stream close, and safe error mapping (auth, rate limit, quota/credits, context length, timeout, connection) |
| Instruction classifier | `tests/unit/test_instruction_classifier.py` | 8 | all six deterministic kinds, repeated-call stability, safe default for blank input |
| Health API | `tests/api/test_health.py` | 3 | 200 shape including provider/model label, no path/secret leakage, 503 when the database is unavailable |
| Task API | `tests/api/test_tasks.py` | 9 | 202 creation without awaiting generation, completion snapshot, 404/422 paths, retrieval while generating, SSE response headers and first frame |
| Conversation API | `tests/api/test_conversations.py` | 8 | create/list/load, 201/202/404/409 contracts, persisted user and assistant turns, context history excluding the active task, conversation isolation, and legacy tasks without a conversation |
| Migrations | `tests/integration/test_migrations.py` | 6 | fresh schema, pragmas, idempotent rerun, rollback, retry, newer/non-contiguous schema rejection |
| Repository | `tests/integration/test_repository.py` | 24 | prompt immutability, ordering, idempotency, concurrent sequence allocation, stopped-task rejection, stale checkpoint/completion rejection, stale cleanup not changing newer task state, failed revision preserving committed answer, atomic cleanup, cancelled transaction recovery, history, reconstruction |
| Recovery | `tests/integration/test_recovery.py` | 5 | active → `INTERRUPTED`, stop → `STOPPED`, drafts/committed answers retained, idempotence, startup-before-serving |
| Generation + SSE | `tests/integration/test_sse.py` | 11 | initial snapshot, ordered token stream, independent subscribers, disconnect does not cancel, overflow → resync → snapshot recovery, heartbeat, checkpoints, partial failure, cancellation in a blocked chunk, shutdown cleanup, snapshot/token deduplication |
| Live instructions + stop | `tests/integration/test_live_instructions.py` | 20 | replacement context and fencing, debounce coalescing, cleanup barrier, cancellation timeout, late stop finalization, failed replacement recovery, manual/repeated stop, idempotent HTTP acceptance, `NEW_TASK`, instruction limits, SSE ordering, stale failure/status suppression, stop with committed answer, supervisor start/timeout/duplicate handoff races, delayed handoff vs stop, stop-after-replacement-timeout cleanup, restart persistence, stale commit rejection |
| UI static serving | `tests/api/test_ui_static.py` | 2 | root HTML shell served, required UI elements present, CSS/JS static assets served |
| UI integration (static/API) | `tests/api/test_ui_integration.py` | 3 | frontend ES modules served, conversation/task API contracts used by the UI, safe rendering/module wiring checks |
| Authentication | `tests/api/test_auth.py` | 7 | unauthenticated rejection, generic invalid-token response, HttpOnly session and CSRF enforcement, bearer access, cross-user 404s, login throttling, expiry/pruning |
| HTTP security | `tests/api/test_http_security.py` | 6 | pre-parse body limit, security headers, trusted-host rejection, docs toggle, production auth/secure-cookie checks, minimum token length |
| Admission limits | `tests/api/test_rate_limits.py` | 6 | per-user and process-wide active-generation caps, daily quota, conversation rate limiting, per-owner SSE cap, bounded limiter key table |
| Backup/restore | `tests/integration/test_backup.py` | 4 | online consistent backup, overwrite protection, restore snapshot, forced replacement, corrupt-file integrity rejection |
| Browser E2E | `e2e/tests/promptflow.spec.js` + `e2e/tests/auth.spec.js` | 12 | Playwright Chromium: conversation creation/sidebar, progressive streaming, multi-turn/reopen, live instruction replacement, stop/recovery, active/completed refresh, sidebar ordering/navigation, mock-provider failure/recovery, browser login/session/logout, desktop/mobile layout |

## Automated browser E2E

The browser suite uses **Playwright Test** with the bundled Chromium browser. It
drives the real frontend, API, SSE stream, coordinator, and SQLite persistence
through a real browser. It never uses the OpenAI provider.

`e2e/global-setup.js` starts three temporary Uvicorn servers and returns a
teardown that stops them and removes their data:

- **Normal server** on port `8050` with a deliberately slow mock stream so token
  growth, stop, live replacement, and refresh-during-generation are observable.
- **Failure server** on port `8051` with the mock provider configured to fail a
  conversation's first turn after two chunks, then stream later turns normally.
  This exercises the safe provider-error UI and a successful recovery turn.
- **Auth server** on port `8052` with `AUTH_REQUIRED=true`, operator-issued
  access tokens, and a non-secure cookie for local HTTP. This exercises browser
  login, authenticated writes with CSRF, session refresh, and logout.

`e2e/server.py` uses an isolated SQLite database under ignored `e2e/.tmp/` and
constructs `Settings(_env_file=None, ai_provider="mock", ...)`. The launcher runs
from that temporary data directory, so the module-level app import cannot read
the project's `.env`, and a developer's provider or OpenAI credentials cannot
affect the served app. The test teardown stops all processes and deletes the
temporary database directories.

Covered workflows:

| Workflow | Browser assertions |
|---|---|
| Conversation creation | First message creates a sidebar entry, marks it active, and persists user/assistant turns |
| Message generation | Live token text grows, then the final answer appears and the task is `COMPLETED` |
| Multi-turn conversation | Two user/assistant pairs remain in order; the conversation can be reopened from the sidebar |
| Live instruction replacement | Instruction is accepted while streaming; snapshot shows `instruction_accepted`, `generation_cancelled`, replacement start/completion, one committed assistant turn, and the updated instruction in the answer |
| Stop generation | UI reports the stop, task becomes `STOPPED`, partial draft remains in the snapshot, no assistant message is committed, and a later message succeeds |
| Refresh restoration | Reload during streaming restores the live task; reload after completion restores history |
| Sidebar/navigation | Three conversations are ordered newest-first and switching shows the correct history |
| Provider failure | Mock failure shows a safe error toast and commits no assistant message; the next turn in the same conversation completes |
| Browser authentication | Wrong token is rejected; valid token hides the login overlay; authenticated writes succeed; refresh keeps the session; logout restores the overlay |
| Responsive layout | Desktop sidebar is visible; 390px drawer opens/closes; no horizontal overflow |

Tests wait for observable API state, SSE-driven DOM changes, and DOM text growth.
They do not use fixed sleeps.

Known limitations:

- Chromium is the only configured browser project.
- Tests run with one worker because they share the three mock servers.
- The failure error is intentionally transient (toast); failed turns do not
  persist an assistant error message.
- Real OpenAI streaming remains unverified because the account has no credits.
- There is no visual-regression or accessibility-audit automation yet.

## Phase 2 requirement traceability

| Requested test | Status | Location / notes |
|---|---|---|
| Normal successful generation | Implemented | `test_get_task_returns_committed_answer_and_timeline` |
| Correct ordering of streamed chunks | Implemented | `test_stream_orders_chunks_and_ends_with_completion` (text and offsets) |
| Initial task snapshot | Implemented | `test_initial_snapshot_and_client_disconnect_do_not_cancel`, `test_event_endpoint_builds_sse_response` |
| Multiple independent SSE subscribers | Implemented | `test_multiple_sse_subscribers_are_independent`; bus-level test also checks queue isolation |
| Client disconnect without cancelling generation | Implemented | Same SSE test closes the frame generator, asserts zero subscribers, then verifies completion |
| Queue overflow and resynchronization | Implemented | `test_slow_subscriber_gets_resync_without_consuming_fast_subscriber` and `test_queue_overflow_emits_resync_and_snapshot_recovers` |
| Provider failure after partial output | Implemented | `test_provider_failure_persists_partial_draft_and_preserves_committed` |
| Cancellation during a blocked provider chunk | Implemented | `test_shutdown_cancels_a_blocked_chunk_and_persists_draft`; provider records propagated cancellation |
| Checkpoint persistence | Implemented | `test_checkpoint_persists_a_prefix_of_the_final_answer` waits for the committed checkpoint event, then reads SQLite |
| Final answer persistence | Implemented | Task API success test and final snapshot assertion after SSE completion |
| Stale generation checkpoint rejection | Implemented | `test_checkpoint_after_invalidation_is_rejected` |
| Stale generation completion rejection | Implemented | `test_stale_generation_cannot_commit` and `test_current_revision_can_commit_and_stale_completion_is_ignored` |
| Task retrieval during generation | Implemented | `test_task_retrieval_during_generation_reports_active_state` |
| Server shutdown with an active worker | Implemented | `test_shutdown_with_active_worker_before_first_chunk`, plus immediate-shutdown reconciliation |
| No real API calls in tests | Implemented | The app constructs only `MockAIProvider`; OpenAI adapter tests inject a fake client. No test requires `OPENAI_API_KEY` or network access. |

## Phase 3 requirement traceability

| Requested test | Status | Location / notes |
|---|---|---|
| Instruction accepted during streaming replaces the attempt | Implemented | `test_instruction_during_generation_cancels_and_replaces`: old draft retained, new complete answer committed |
| Persist before HTTP 202 and preserve order/text | Implemented | Same test plus `test_duplicate_instruction_id_is_idempotent_over_http`; response returns before the replacement finishes |
| Rapid instructions coalesce into one replacement | Implemented | `test_three_instructions_during_debounce_make_one_replacement`; all three persisted, only generation v4 created |
| Context reconstruction | Implemented | Replacement request assertions cover immutable prompt, ordered instructions, kinds, previous draft/version |
| Wait for provider cleanup before replacement | Implemented | `test_replacement_waits_for_provider_cleanup`; a cancellation gate proves no second stream starts early and `max_active == 1` |
| Cancellation timeout blocks replacement | Implemented | `test_instruction_cancellation_timeout_does_not_start_replacement`; explicit error and `CANCELLING` |
| No stale commit/checkpoint after invalidation | Implemented | `test_stale_generation_cannot_commit_after_instruction`; repository-level fences also cover cleanup |
| Stale failure cannot publish current status | Implemented | `test_stale_provider_error_does_not_publish_current_failed_status`; old generation may be `FAILED`, task stays in replacement flow |
| Failed replacement preserves committed answer and draft | Implemented | `test_failed_replacement_preserves_committed_and_partial_draft`; a later instruction recovers from the failed draft |
| Manual stop preserves latest draft | Implemented | `test_manual_stop_cancels_worker_and_prevents_restart` |
| Repeated stop is idempotent and does not restart | Implemented | Same test; repeated response has `changed: false` and stays `STOPPED` |
| Stop during a pending replacement | Implemented | `test_stop_during_debounce_cancels_pending_replacement` |
| Stop cleanup timeout then late completion | Implemented | `test_stop_timeout_stays_cancelling_then_late_cleanup_stops`; never claims `STOPPED` early |
| Stop after an earlier replacement timeout | Implemented | `test_stop_after_replacement_timeout_finalizes_on_late_cleanup`; stop reason wins, so late provider cleanup finalizes `STOPPED` |
| Instruction ordering vs stop | Implemented | Stop-after-instruction and instruction-after-stop paths in `test_manual_stop_...`; SQLite transaction order is the rule, with a delayed-handoff test |
| Coordinator handoff race | Implemented | `test_instruction_during_supervisor_handoff_starts_latest_replacement`; an instruction accepted in the start-return window is not stranded |
| Timeout handoff race | Implemented | `test_instruction_during_timeout_handoff_starts_latest_replacement`; an instruction accepted while the timed-out supervisor winds down still starts the latest replacement |
| Duplicate coordinator handoff | Implemented | `test_duplicate_coordinator_handoff_does_not_cancel_replacement`; a delayed handoff for an already-current target does not cancel its worker, restart a completed task, or start a duplicate replacement |
| Delayed handoff cannot revive stop | Implemented | `test_late_instruction_handoff_cannot_revive_a_stop`; target/stop flags stay monotonic |
| Idempotent `client_instruction_id` | Implemented | Repository test plus HTTP test; one row, no second version bump, persisted classification wins |
| `NEW_TASK` is explicit, not silent | Implemented | `test_instruction_validation_and_new_task_classification`; response advisory and immutable prompt |
| Instruction validation and per-task cap | Implemented | Same test: blank/oversized/limit/missing-task paths |
| SSE replacement and stop ordering | Implemented | `test_sse_reports_instruction_and_replacement_order`; live timeout tests assert `cancellation_timeout` and late `task_stopped` |
| Restart persistence | Implemented | `test_recovery_keeps_instructions_committed_answer_and_draft` |
| Independent subscribers / snapshot recovery | Implemented | Existing Phase 2 SSE suite remains green; new events use the same bounded bus |

## Phase 5 requirement traceability

| Requirement | Status | Location / notes |
|---|---|---|
| Real OpenAI Responses-API provider | Implemented, successful live call pending | `app/services/openai_provider.py`; `AsyncOpenAI.responses.create(..., stream=True)` only; no Chat Completions or Assistants API |
| Official SDK, backend-only key | Implemented | `openai==2.54.0` (Python 3.14-compatible); `SecretStr` setting; SDK imported only for `AI_PROVIDER=openai`; no key in HTML/JS/SQLite/responses/logs |
| Safe provider failure handling | Implemented | `tests/unit/test_openai_provider.py`: auth, rate limit, quota, context length, timeout, connection, bad request, permission; mapped to stable `ProviderError` codes |
| Cancellation and stream cleanup | Implemented | Provider test asserts cancellation re-raises and the stream is closed; coordinator cleanup/fencing unchanged |
| Mock provider remains functional | Implemented | All mock/provider and orchestration suites pass unchanged |
| Normal tests need no API key | Implemented | Suite runs offline; OpenAI tests use a fake client; no network in tests |
| Multi-turn conversations persisted | Implemented | `tests/api/test_conversations.py`; `conversations` + `conversation_messages`; user/assistant turns survive reload |
| Additive migration; legacy tasks valid | Implemented | Migration v2 adds tables and nullable `tasks.conversation_id`; migration tests and a legacy-task conversation test |
| Context from local SQLite | Implemented | `test_conversation_context_includes_prior_committed_turns`; repository history ordered by `sequence_no` |
| Exclude uncommitted drafts and active task | Implemented | History comes from committed `conversation_messages`; current task's own message is filtered from provider history |
| Configurable history limit | Implemented | `CONVERSATION_HISTORY_LIMIT`; coordinator passes the most recent N messages |
| No `previous_response_id` | Implemented | Provider request is fully reconstructed locally; `store=False`; adapter receives message history |
| One active generation per conversation | Implemented | `POST /conversations/{id}/messages` returns **409** while a task is `GENERATING`, `UPDATE_PENDING`, `REVISING`, or `CANCELLING` |
| Live instructions only affect the active task | Implemented | UI sends live updates to the existing task; conversation messages are separate |
| Terminal task allows next message | Implemented | A completed/failed/stopped task permits a new task in the same conversation |
| Existing task/SSE contracts preserved | Implemented | Task API and SSE tests are unchanged; conversation layer creates normal tasks |
| Snapshot-authoritative UI, guarded token appends | Implemented | `token_delta` applied only on matching generation version and offset; otherwise snapshot refetch |
| Safe Markdown without unsafe `innerHTML` | Implemented | `render.js` builds DOM via `createElement`/`textContent`; static UI tests check wiring |
| ChatGPT-style UI, mobile, refresh recovery | Implemented | Conversation sidebar, composer modes, stop, live chips, mobile drawer, `sessionStorage` conversation ID |
| Browser verification | Passed with automated Playwright + mock provider | `e2e/tests/promptflow.spec.js`: 11 Chromium tests covering streaming, instruction replacement, stop, multi-turn, active/completed refresh, sidebar ordering/navigation, provider failure/recovery, and 390px drawer/overflow. Replaces the earlier manual headless Edge check. |
| Live OpenAI verification | **Partially verified; streaming pending** | Key/model configured. The request authenticated but failed with `credit_balance_exhausted`; the app recorded `openai_quota_error`. Invalid-key handling recorded `openai_auth_error`. Successful streaming, multi-turn, stop, and live-instruction checks remain pending until credits are available. |

## Notes on SSE and concurrency testing

Starlette's `TestClient` and httpx's `ASGITransport` buffer a complete ASGI
response body, so an intentionally infinite SSE stream cannot be consumed
through them. Tests therefore exercise the real SSE frame generator
(`prepare_event_stream` → `EventStream.frames`) directly and additionally call
the route function to verify the streaming response headers and first frame.
This avoids sleeps and hangs while testing the same production code path.

Concurrency tests use `asyncio.Event` barriers (`started`, `blocked`, `release`,
`cleanup_started`, `cleanup_gate`, `ManualDebounce`) rather than arbitrary
delays. The controlled provider also records overlap so a replacement that
started too early fails the test. The only time-based mechanism in a test is the
configured checkpoint interval and the deliberate short
`CANCELLATION_TIMEOUT_SECONDS` used to exercise timeout handling; tests wait for
the resulting event rather than sleeping for a guessed duration.

## Manual Phase 2 checks

1. Copy `.env.example` to `.env`; leave `AI_PROVIDER=mock`.
2. Start `python -m uvicorn app.main:app --reload`.
3. `POST /api/tasks` with `{"prompt":"Explain event loops."}`; expect HTTP 202.
4. Open `GET /api/tasks/{id}/events`; expect a `snapshot` event, then
   `generation_started`, token deltas, checkpoints, and `generation_completed`.
5. Open `GET /api/tasks/{id}` after completion; expect `COMPLETED` and a
   committed answer. Token events are not in `events` history.
6. Close an SSE connection while generation is still running and confirm the
   task still completes.
7. Stop the server during a slow generation; restart it and confirm the task is
   `INTERRUPTED` with its last draft retained.

## Manual Phase 3 checks

1. Create a task with a long prompt and open its SSE stream.
2. While tokens are arriving, `POST /instructions` with
   `{"content":"Use simple English."}`. Expect HTTP 202 immediately and SSE
   ordering: `instruction_accepted`, `generation_invalidated`,
   `draft_preserved`, `context_updated`, `generation_restarted`,
   `generation_started`, then a complete replacement answer.
3. Send three rapid instructions during the debounce window and confirm all are
   listed in order but only one replacement generation starts.
4. Retry the same instruction with the same `client_instruction_id`; expect one
   persisted instruction and `duplicate: true`.
5. Submit an instruction beginning "Start a new task..." and confirm the response
   has `requires_new_task: true` and the original prompt is unchanged.
6. During generation, `POST /stop`; expect HTTP 202 and `CANCELLING`, then
   `task_stopped` and `STOPPED` after cleanup. The latest partial draft must
   remain visible. Repeat `/stop` and confirm `changed: false`.
7. After `STOPPED`, try another instruction; expect HTTP 409.
8. Restart the server after an interrupted replacement; confirm instructions,
   committed answer, and the latest draft survive.
9. When a provider ignores cancellation, confirm the task remains `CANCELLING`
   with an explicit `cancellation_timeout` SSE error and no replacement starts.

## Manual Phase 5 checks

Run with the default mock provider first; run the live OpenAI checks only when a
valid key with available credits is configured.

1. Copy `.env.example` to `.env` and keep `AI_PROVIDER=mock`.
2. Start `python -m uvicorn app.main:app`. Open <http://127.0.0.1:8000/>.
3. Send a first message. Confirm a conversation appears in the sidebar, the
   assistant streams, and the answer renders as safe Markdown.
4. While streaming, submit a live instruction. Confirm it appears in the active
   turn, the old attempt is replaced, and a single coherent answer is committed.
5. Press **Stop generating**. Confirm `CANCELLING` until cleanup, then `STOPPED`,
   with the latest partial draft preserved.
6. Send a second message after the first turn is terminal. Confirm the task is
   new, the conversation is the same, and prior turns influence the mock answer.
7. Reload the page. Confirm the selected conversation is restored from
   `sessionStorage`, stored turns reload from SQLite, and no live token history is
   replayed.
8. Open an older conversation from the sidebar; confirm its messages and task
   state load.
9. At a narrow viewport (~390px), confirm the sidebar becomes a drawer, the page
   has no horizontal overflow, and controls remain keyboard accessible.
10. To verify the live provider: set `AI_PROVIDER=openai`, `OPENAI_API_KEY`, and
    `OPENAI_MODEL` in `.env`, start the server, and repeat steps 3–8 with a small
    `OPENAI_MAX_OUTPUT_TOKENS`. Confirm `GET /api/health` reports the model label
    without any key. This live step is **pending** in the recorded verification.
