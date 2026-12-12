"""Admission control, quota, and SSE connection-limit tests."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.core.errors import StreamLimitExceeded
from app.security.rate_limit import RateLimitExceeded, RateLimiter
from app.services.mock_provider import MockAIProvider
from tests.helpers import running_app

pytestmark = pytest.mark.anyio


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {"database_path": tmp_path / "limits.db"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def test_per_user_active_generation_limit(tmp_path: Path) -> None:
    provider = MockAIProvider(block_before_start=True)
    provider.release.clear()
    async with running_app(
        _settings(tmp_path, max_active_generations_per_user=1),
        provider=provider,
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            first = await client.post("/api/tasks", json={"prompt": "first"})
            assert first.status_code == 202
            await asyncio.wait_for(provider.blocked.wait(), timeout=2)

            second = await client.post("/api/tasks", json={"prompt": "second"})
            assert second.status_code == 429
            assert "active generation limit" in second.json()["detail"]

            provider.release.set()
            await app.state.coordinator.wait_for_idle(
                first.json()["task_id"], timeout=5
            )


async def test_global_active_generation_limit(tmp_path: Path) -> None:
    provider = MockAIProvider(block_before_start=True)
    provider.release.clear()
    async with running_app(
        _settings(tmp_path, max_concurrent_generations=1),
        provider=provider,
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            first = await client.post("/api/tasks", json={"prompt": "first"})
            assert first.status_code == 202
            await asyncio.wait_for(provider.blocked.wait(), timeout=2)

            second = await client.post("/api/tasks", json={"prompt": "second"})
            assert second.status_code == 429
            assert "server is at its active generation limit" in second.json()["detail"]

            provider.release.set()
            await app.state.coordinator.wait_for_idle(
                first.json()["task_id"], timeout=5
            )


async def test_daily_generation_quota(tmp_path: Path) -> None:
    provider = MockAIProvider(block_before_start=True)
    provider.release.clear()
    async with running_app(
        _settings(tmp_path, generation_quota_per_day=1),
        provider=provider,
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            first = await client.post("/api/tasks", json={"prompt": "first"})
            assert first.status_code == 202
            await asyncio.wait_for(provider.blocked.wait(), timeout=2)

            second = await client.post("/api/tasks", json={"prompt": "second"})
            assert second.status_code == 429
            assert "Daily generation quota" in second.json()["detail"]

            provider.release.set()
            await app.state.coordinator.wait_for_idle(
                first.json()["task_id"], timeout=5
            )


async def test_conversation_creation_rate_limit(tmp_path: Path) -> None:
    async with running_app(
        _settings(tmp_path, rate_limit_conversation_requests=1)
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            assert (
                await client.post("/api/conversations", json={})
            ).status_code == 201
            second = await client.post("/api/conversations", json={})
            assert second.status_code == 429
            assert second.headers["retry-after"]


async def test_sse_connection_limit_per_owner(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        bus = app.state.event_bus
        first = bus.subscribe("task-1", owner_id="alice", max_per_owner=1)
        with pytest.raises(StreamLimitExceeded):
            bus.subscribe("task-1", owner_id="alice", max_per_owner=1)
        bus.unsubscribe(first)
        second = bus.subscribe("task-1", owner_id="alice", max_per_owner=1)
        bus.unsubscribe(second)


async def test_rate_limiter_bounds_its_key_table() -> None:
    limiter = RateLimiter(max_keys=2)
    await limiter.check("client-a", limit=10, window_seconds=60)
    await limiter.check("client-b", limit=10, window_seconds=60)
    with pytest.raises(RateLimitExceeded):
        await limiter.check("client-c", limit=10, window_seconds=60)
    assert limiter.tracked_keys == 2
    # Existing keys keep working; only new keys fail while the table is full.
    await limiter.check("client-a", limit=10, window_seconds=60)
