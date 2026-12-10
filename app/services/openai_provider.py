"""OpenAI Responses API provider.

This module uses the official OpenAI Python SDK. It is imported only when the
OpenAI provider is selected, so mock-mode tests do not require API credentials.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    AsyncOpenAI,
    AuthenticationError,
    BadRequestError,
    PermissionDeniedError,
    RateLimitError,
)

from app.services.ai_provider import GenerationRequest, ProviderError

_SYSTEM_INSTRUCTIONS = (
    "You are PromptFlow, a helpful assistant. "
    "Answer the user's current request clearly and directly. "
    "When live revision instructions are provided, produce one coherent updated "
    "answer that incorporates them. Do not mention internal version numbers, "
    "draft mechanics, or hidden system details."
)


_QUOTA_MARKERS = ("quota", "billing", "credit", "insufficient", "exhausted")


def _is_quota_error(code: object, message: str) -> bool:
    text = f"{code or ''} {message}".lower()
    return any(marker in text for marker in _QUOTA_MARKERS)


def _classify_api_status_error(exc: APIStatusError) -> ProviderError:
    status = getattr(exc, "status_code", None)
    message = str(exc).lower()

    if isinstance(exc, AuthenticationError) or status == 401:
        return ProviderError("openai_auth_error", "OpenAI authentication failed. Check your API key.")
    if isinstance(exc, PermissionDeniedError) or status == 403:
        return ProviderError("openai_permission_error", "OpenAI denied access to the requested model or resource.")
    if isinstance(exc, RateLimitError) or status == 429:
        if _is_quota_error(getattr(exc, "code", None), message):
            return ProviderError("openai_quota_error", "OpenAI quota or billing limit was reached.")
        return ProviderError("openai_rate_limit", "OpenAI rate limit was reached. Please try again shortly.")
    if isinstance(exc, BadRequestError) or status == 400:
        if "context" in message or "token" in message or "length" in message:
            return ProviderError("openai_context_length", "The request was too large for the configured model.")
        if "model" in message:
            return ProviderError("openai_invalid_model", "The configured OpenAI model was rejected.")
        return ProviderError("openai_bad_request", "OpenAI rejected the request.")
    if status == 404:
        return ProviderError("openai_not_found", "The configured OpenAI model or endpoint was not found.")
    if status is not None and status >= 500:
        return ProviderError("openai_server_error", "OpenAI had a temporary server error.")
    return ProviderError("openai_error", "OpenAI request failed.")


def _build_input(request: GenerationRequest) -> list[dict[str, Any]]:
    messages: list[dict[str, Any]] = []

    for item in request.history:
        content = item.content.strip()
        if not content:
            continue
        if item.role not in {"user", "assistant"}:
            continue
        messages.append({"role": item.role, "content": content})

    messages.append({"role": "user", "content": request.prompt})

    if request.instructions:
        lines = [
            "Live revision instructions for the current answer (latest wins when instructions conflict):",
        ]
        for index, (kind, content) in enumerate(zip(request.instruction_kinds, request.instructions), start=1):
            label = kind or "INSTRUCTION"
            lines.append(f"{index}. [{label}] {content}")
        lines.append("")
        lines.append("Apply these instructions to the current request and produce one coherent updated answer.")
        messages.append({"role": "user", "content": "\n".join(lines)})

    if request.previous_draft and request.previous_draft.strip():
        messages.append(
            {
                "role": "user",
                "content": (
                    "Previous partial draft (reference only; it may be incomplete or superseded). "
                    "Do not copy it verbatim unless it still fits the latest instructions:\n\n"
                    + request.previous_draft
                ),
            }
        )

    return messages


class OpenAIProvider:
    """Async OpenAI provider backed by the Responses API."""

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_seconds: float = 120.0,
        max_output_tokens: int | None = None,
        client: Any | None = None,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._client = client or AsyncOpenAI(api_key=api_key, timeout=timeout_seconds)

    @property
    def name(self) -> str:
        return "openai"

    async def stream(self, request: GenerationRequest) -> AsyncIterator[str]:
        params: dict[str, Any] = {
            "model": self._model,
            "instructions": _SYSTEM_INSTRUCTIONS,
            "input": _build_input(request),
            "stream": True,
            "store": False,
        }
        if self._max_output_tokens is not None:
            params["max_output_tokens"] = self._max_output_tokens

        stream: Any = None
        saw_delta = False
        completed = False
        try:
            stream = await self._client.responses.create(**params)
            async for event in stream:
                event_type = getattr(event, "type", None)

                if event_type == "response.output_text.delta":
                    delta = getattr(event, "delta", None)
                    if isinstance(delta, str) and delta:
                        saw_delta = True
                        yield delta
                    continue

                if event_type == "response.completed":
                    completed = True
                    break

                if event_type == "response.failed":
                    response = getattr(event, "response", None)
                    error = getattr(response, "error", None)
                    code = getattr(error, "code", None) or "openai_failed"
                    msg = getattr(error, "message", None) or "OpenAI generation failed."
                    if _is_quota_error(code, msg if isinstance(msg, str) else ""):
                        raise ProviderError(
                            "openai_quota_error",
                            "OpenAI quota or billing limit was reached.",
                        )
                    # Never expose raw provider internals; map to safe message.
                    safe = "OpenAI generation failed."
                    if isinstance(code, str) and "context" in code:
                        safe = "The request was too large for the configured model."
                    elif isinstance(msg, str) and "context" in msg.lower():
                        safe = "The request was too large for the configured model."
                    raise ProviderError("openai_failed", safe)

                if event_type == "response.incomplete":
                    response = getattr(event, "response", None)
                    details = getattr(response, "incomplete_details", None)
                    reason = getattr(details, "reason", None)
                    if reason == "max_output_tokens":
                        raise ProviderError(
                            "openai_incomplete",
                            "The model stopped because the output token limit was reached.",
                        )
                    raise ProviderError("openai_incomplete", "OpenAI returned an incomplete response.")

                if event_type == "error":
                    message = getattr(event, "message", None)
                    code = getattr(event, "code", None)
                    if _is_quota_error(code, message if isinstance(message, str) else ""):
                        raise ProviderError(
                            "openai_quota_error",
                            "OpenAI quota or billing limit was reached.",
                        )
                    safe = "OpenAI streaming failed."
                    if isinstance(message, str) and "context" in message.lower():
                        safe = "The request was too large for the configured model."
                    raise ProviderError("openai_stream_error", safe)

            if not completed:
                # Stream ended without a terminal success event.
                raise ProviderError("openai_stream_error", "OpenAI stream ended before completion.")

            if not saw_delta:
                # Completed but no text; treat as empty output.
                raise ProviderError("empty_output", "The provider finished without producing an answer.")

        except asyncio.CancelledError:
            # Propagate cancellation; cleanup happens in finally.
            raise
        except ProviderError:
            raise
        except AuthenticationError as exc:
            raise _classify_api_status_error(exc) from exc
        except PermissionDeniedError as exc:
            raise _classify_api_status_error(exc) from exc
        except RateLimitError as exc:
            raise _classify_api_status_error(exc) from exc
        except BadRequestError as exc:
            raise _classify_api_status_error(exc) from exc
        except APITimeoutError as exc:
            raise ProviderError("openai_timeout", "OpenAI request timed out.") from exc
        except APIConnectionError as exc:
            raise ProviderError("openai_connection_error", "Could not connect to OpenAI.") from exc
        except APIStatusError as exc:
            raise _classify_api_status_error(exc) from exc
        except APIError as exc:
            message = str(exc)
            if _is_quota_error(getattr(exc, "code", None), message):
                raise ProviderError(
                    "openai_quota_error",
                    "OpenAI quota or billing limit was reached.",
                ) from exc
            raise ProviderError("openai_error", "OpenAI request failed.") from exc
        except Exception as exc:
            # Avoid leaking internals.
            raise ProviderError("openai_error", "OpenAI request failed.") from exc
        finally:
            if stream is not None:
                close = getattr(stream, "close", None)
                if callable(close):
                    try:
                        result = close()
                        if asyncio.iscoroutine(result):
                            await result
                    except Exception:
                        pass

    async def aclose(self) -> None:
        close = getattr(self._client, "close", None)
        if callable(close):
            result = close()
            if asyncio.iscoroutine(result):
                await result
