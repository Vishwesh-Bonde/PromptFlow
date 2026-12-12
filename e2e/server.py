"""Start an isolated, deterministic PromptFlow server for browser tests.

The launcher always uses the mock provider and a temporary SQLite database. The
served app is constructed without reading ``.env`` and never requires an API key.
Two settings profiles are used by the Playwright harness:

* the default fast-enough stream for interaction tests;
* a failure profile that raises the mock provider error after two chunks for a
  conversation's first turn, then streams later turns normally so the browser
  suite can verify recovery.

When ``--data-dir`` is supplied, the Playwright global setup owns that directory
and removes it after stopping the servers. Without the flag, the launcher creates
its own temporary directory and removes it on normal process exit.
"""

from __future__ import annotations

import argparse
import atexit
import os
import shutil
import sys
import tempfile
from collections.abc import AsyncIterator
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

# app.main creates a module-level app at import time. Force the safe default
# before importing it so a developer's .env can never select the OpenAI provider.
os.environ["AI_PROVIDER"] = "mock"

import uvicorn  # noqa: E402

from app.config import Settings  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.ai_provider import GenerationRequest  # noqa: E402
from app.services.mock_provider import MockAIProvider  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run PromptFlow for Playwright E2E tests")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--stream-delay-ms", type=int, default=70)
    parser.add_argument("--chunk-chars", type=int, default=10)
    parser.add_argument("--initial-delay-ms", type=int, default=150)
    parser.add_argument("--failure-after-chunks", type=int, default=None)
    parser.add_argument(
        "--fail-first-turn",
        action="store_true",
        help="Fail the first generation of each conversation, then stream normally",
    )
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=None,
        help="Directory for the temporary SQLite database (managed by the caller)",
    )
    parser.add_argument(
        "--auth-token",
        default=None,
        help="Require this access token and serve the browser login flow",
    )
    args = parser.parse_args()
    if args.fail_first_turn and args.failure_after_chunks is None:
        parser.error("--fail-first-turn requires --failure-after-chunks")
    return args


class FailFirstTurnProvider:
    """Fail a conversation's first generation, then stream normally.

    A first turn has no committed conversation history. Its persisted user
    message becomes history for the next turn, which provides a deterministic,
    repeatable recovery path without restarting the provider.
    """

    def __init__(self, settings: Settings, failure_after_chunks: int) -> None:
        self._failure = MockAIProvider(
            chunk_chars=settings.mock_stream_chunk_chars,
            chunk_delay_ms=settings.mock_stream_delay_ms,
            initial_delay_ms=settings.mock_initial_delay_ms,
            failure_after_chunks=failure_after_chunks,
        )
        self._normal = MockAIProvider(
            chunk_chars=settings.mock_stream_chunk_chars,
            chunk_delay_ms=settings.mock_stream_delay_ms,
            initial_delay_ms=settings.mock_initial_delay_ms,
        )

    @property
    def name(self) -> str:
        return "mock"

    async def stream(self, request: GenerationRequest) -> AsyncIterator[str]:
        provider = self._failure if not request.history else self._normal
        async for chunk in provider.stream(request):
            yield chunk

    async def aclose(self) -> None:
        await self._failure.aclose()
        await self._normal.aclose()


def main() -> None:
    args = parse_args()
    if args.data_dir is None:
        data_dir = Path(tempfile.mkdtemp(prefix="promptflow-e2e-"))
        atexit.register(shutil.rmtree, data_dir, ignore_errors=True)
    else:
        data_dir = args.data_dir.resolve()
        data_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        _env_file=None,
        ai_provider="mock",
        database_path=data_dir / "promptflow-e2e.db",
        mock_stream_delay_ms=args.stream_delay_ms,
        mock_stream_chunk_chars=args.chunk_chars,
        mock_initial_delay_ms=args.initial_delay_ms,
        mock_failure_after_chunks=args.failure_after_chunks,
        instruction_debounce_ms=100,
        checkpoint_interval_ms=100,
        provider_timeout_seconds=30.0,
        cancellation_timeout_seconds=5.0,
        auth_required=args.auth_token is not None,
        auth_tokens=(
            {"e2e-owner": args.auth_token} if args.auth_token is not None else {}
        ),
        auth_cookie_secure=False,
    )
    provider = None
    if args.fail_first_turn:
        assert args.failure_after_chunks is not None
        provider = FailFirstTurnProvider(settings, args.failure_after_chunks)
    app = create_app(settings, provider=provider)
    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
