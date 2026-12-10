"""OpenAI provider behaviour tests using a fake SDK client (no network)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from types import SimpleNamespace

import httpx
import openai
import pytest

from app.services.ai_provider import GenerationRequest, HistoryMessage
from app.services.openai_provider import OpenAIProvider, _build_input


class FakeStream:
    """Minimal async stream that mimics the OpenAI Responses event stream."""

    def __init__(self, events, *, block_after: int | None = None) -> None:
        self._events = list(events)
        self._index = 0
        self._block_after = block_after
        self._gate = asyncio.Event()
        self.closed = False

    def __aiter__(self) -> "FakeStream":
        return self

    async def __anext__(self):
        if self._block_after is not None and self._index == self._block_after:
            await self._gate.wait()
        if self._index >= len(self._events):
            raise StopAsyncIteration
        event = self._events[self._index]
        self._index += 1
        return event

    async def close(self) -> None:
        self.closed = True


class FakeResponses:
    def __init__(self, *, stream=None, error: Exception | None = None) -> None:
        self._stream = stream
        self._error = error
        self.params: dict | None = None

    async def create(self, **params):
        self.params = params
        if self._error is not None:
            raise self._error
        assert self._stream is not None
        return self._stream


class FakeClient:
    def __init__(self, responses: FakeResponses) -> None:
        self.responses = responses
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def _delta(text: str) -> SimpleNamespace:
    return SimpleNamespace(type="response.output_text.delta", delta=text)


def _completed() -> SimpleNamespace:
    return SimpleNamespace(type="response.completed", response=SimpleNamespace())


def _provider_for(
    responses: FakeResponses,
) -> tuple[OpenAIProvider, FakeClient]:
    client = FakeClient(responses)
    provider = OpenAIProvider(
        api_key="test-key",
        model="test-model",
        timeout_seconds=5,
        max_output_tokens=128,
        client=client,
    )
    return provider, client


async def _collect(provider: OpenAIProvider, request: GenerationRequest) -> list[str]:
    chunks: list[str] = []
    async for chunk in provider.stream(request):
        chunks.append(chunk)
    return chunks


@pytest.mark.anyio
async def test_streams_multiple_text_deltas_and_completes() -> None:
    stream = FakeStream(
        [_delta("Hello"), _delta(" "), _delta("world"), _completed()]
    )
    responses = FakeResponses(stream=stream)
    provider, _ = _provider_for(responses)

    chunks = await _collect(provider, GenerationRequest(prompt="hi"))

    assert chunks == ["Hello", " ", "world"]
    assert stream.closed is True
    assert responses.params is not None
    assert responses.params["stream"] is True
    assert responses.params["model"] == "test-model"
    assert responses.params["max_output_tokens"] == 128
    assert responses.params["store"] is False


@pytest.mark.anyio
async def test_empty_output_is_an_error() -> None:
    stream = FakeStream([_completed()])
    provider, _ = _provider_for(FakeResponses(stream=stream))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "empty_output"


@pytest.mark.anyio
async def test_stream_without_completion_is_an_error() -> None:
    stream = FakeStream([_delta("partial")])
    provider, _ = _provider_for(FakeResponses(stream=stream))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_stream_error"
    assert stream.closed is True


@pytest.mark.anyio
async def test_failed_response_is_reported() -> None:
    failure = SimpleNamespace(
        type="response.failed",
        response=SimpleNamespace(
            error=SimpleNamespace(code="server_error", message="boom")
        ),
    )
    provider, _ = _provider_for(FakeResponses(stream=FakeStream([failure])))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_failed"
    assert "boom" not in str(caught.value)


@pytest.mark.anyio
async def test_incomplete_response_is_reported() -> None:
    incomplete = SimpleNamespace(
        type="response.incomplete",
        response=SimpleNamespace(
            incomplete_details=SimpleNamespace(reason="max_output_tokens")
        ),
    )
    provider, _ = _provider_for(FakeResponses(stream=FakeStream([incomplete])))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_incomplete"


@pytest.mark.anyio
async def test_auth_error_is_classified_without_secrets() -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    error = openai.AuthenticationError(
        "invalid key sk-secret", response=httpx.Response(401, request=request), body=None
    )
    provider, _ = _provider_for(FakeResponses(error=error))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_auth_error"
    assert "sk-secret" not in str(caught.value)


@pytest.mark.anyio
async def test_rate_limit_error_is_classified() -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    error = openai.RateLimitError(
        "slow down", response=httpx.Response(429, request=request), body=None
    )
    provider, _ = _provider_for(FakeResponses(error=error))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_rate_limit"


@pytest.mark.anyio
async def test_credit_balance_error_is_classified_as_quota() -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    error = openai.APIError(
        "You have no credits remaining.",
        request=request,
        body={"code": "credit_balance_exhausted"},
    )
    provider, _ = _provider_for(FakeResponses(error=error))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_quota_error"
    assert "credit" not in str(caught.value).lower()


@pytest.mark.anyio
async def test_timeout_is_classified() -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    provider, _ = _provider_for(FakeResponses(error=openai.APITimeoutError(request=request)))

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_timeout"


@pytest.mark.anyio
async def test_connection_error_is_classified() -> None:
    request = httpx.Request("POST", "https://api.openai.com/v1/responses")
    provider, _ = _provider_for(
        FakeResponses(error=openai.APIConnectionError(request=request))
    )

    with pytest.raises(Exception) as caught:
        await _collect(provider, GenerationRequest(prompt="hi"))

    assert getattr(caught.value, "code", None) == "openai_connection_error"


@pytest.mark.anyio
async def test_cancellation_propagates_and_closes_the_stream() -> None:
    stream = FakeStream([_delta("one"), _delta("two")], block_after=1)
    provider, _ = _provider_for(FakeResponses(stream=stream))

    async def consume() -> None:
        async for _ in provider.stream(GenerationRequest(prompt="hi")):
            pass

    task = asyncio.create_task(consume())
    await asyncio.sleep(0.05)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert stream.closed is True


@pytest.mark.anyio
async def test_aclose_closes_client() -> None:
    provider, client = _provider_for(FakeResponses(stream=FakeStream([])))

    await provider.aclose()

    assert client.closed is True


def test_input_contains_history_instructions_and_draft() -> None:
    request = GenerationRequest(
        prompt="current question",
        instructions=("be shorter",),
        instruction_kinds=("ADDITION",),
        previous_draft="old partial",
        history=(
            HistoryMessage(role="user", content="previous question"),
            HistoryMessage(role="assistant", content="previous answer"),
        ),
    )

    messages = _build_input(request)

    assert messages[0] == {"role": "user", "content": "previous question"}
    assert messages[1] == {"role": "assistant", "content": "previous answer"}
    assert messages[2] == {"role": "user", "content": "current question"}
    assert "be shorter" in messages[3]["content"]
    assert "old partial" in messages[4]["content"]


def test_input_skips_blank_history() -> None:
    request = GenerationRequest(
        prompt="only prompt",
        history=(HistoryMessage(role="assistant", content="   "),),
    )

    assert _build_input(request) == [{"role": "user", "content": "only prompt"}]
