"""Provider construction.

The mock provider remains the default for development and tests. The OpenAI
provider is selected only when explicitly configured.
"""

from __future__ import annotations

from app.config import Settings
from app.services.ai_provider import AIProvider
from app.services.mock_provider import MockAIProvider


def create_provider(settings: Settings) -> AIProvider:
    if settings.ai_provider == "mock":
        return MockAIProvider(
            chunk_chars=settings.mock_stream_chunk_chars,
            chunk_delay_ms=settings.mock_stream_delay_ms,
            initial_delay_ms=settings.mock_initial_delay_ms,
            failure_after_chunks=settings.mock_failure_after_chunks,
        )

    if settings.ai_provider == "openai":
        from app.services.openai_provider import OpenAIProvider

        api_key = settings.openai_api_key.get_secret_value() if settings.openai_api_key else ""
        model = (settings.openai_model or "").strip()
        if not api_key:
            raise RuntimeError("OPENAI_API_KEY must be set when AI_PROVIDER=openai")
        if not model:
            raise RuntimeError("OPENAI_MODEL must be set when AI_PROVIDER=openai")
        return OpenAIProvider(
            api_key=api_key,
            model=model,
            timeout_seconds=settings.openai_timeout_seconds,
            max_output_tokens=settings.openai_max_output_tokens,
        )

    raise RuntimeError(f"Unsupported AI provider: {settings.ai_provider}")
