"""Authentication, authorization, CSRF, and session lifecycle tests."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.security.auth import SessionStore
from app.services.mock_provider import MockAIProvider
from tests.helpers import running_app

pytestmark = pytest.mark.anyio

_ALICE_TOKEN = "alice-token-0123456789abcdef"
_BOB_TOKEN = "bob-token-0123456789abcdef"


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {
        "database_path": tmp_path / "auth.db",
        "environment": "test",
        "auth_required": True,
        "auth_tokens": {
            "alice": _ALICE_TOKEN,
            "bob": _BOB_TOKEN,
        },
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def _login(client: httpx.AsyncClient, token: str) -> str:
    response = await client.post("/api/auth/login", json={"token": token})
    assert response.status_code == 200, response.text
    csrf = response.json()["csrf_token"]
    assert csrf
    return csrf


async def test_unauthenticated_requests_are_rejected(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            assert (await client.get("/api/conversations")).status_code == 401
            assert (await client.post("/api/conversations", json={})).status_code == 401
            assert (await client.get("/api/tasks/nope")).status_code == 401
            assert (await client.get("/api/tasks/nope/events")).status_code == 401


async def test_login_invalid_token_is_generic_401(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.post(
                "/api/auth/login", json={"token": "definitely-not-valid-token"}
            )
            assert response.status_code == 401
            assert response.json()["detail"] == "Invalid access token."


async def test_session_authentication_and_csrf(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            csrf = await _login(client, _ALICE_TOKEN)

            status = await client.get("/api/auth/status")
            assert status.json()["authenticated"] is True
            assert status.json()["user_id"] == "alice"
            assert status.json()["csrf_token"] == csrf

            denied = await client.post("/api/conversations", json={})
            assert denied.status_code == 403

            created = await client.post(
                "/api/conversations",
                json={},
                headers={"X-CSRF-Token": csrf},
            )
            assert created.status_code == 201

            logged_out = await client.post(
                "/api/auth/logout",
                headers={"X-CSRF-Token": csrf},
            )
            assert logged_out.status_code == 200
            assert (await client.get("/api/conversations")).status_code == 401


async def test_bearer_token_authentication_bypasses_csrf(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            headers = {"Authorization": f"Bearer {_ALICE_TOKEN}"}
            response = await client.post(
                "/api/conversations", json={}, headers=headers
            )
            assert response.status_code == 201
            assert response.headers.get("set-cookie") is None


async def test_cross_user_access_is_denied(tmp_path: Path) -> None:
    provider = MockAIProvider(block_before_start=True)
    provider.release.clear()
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with (
            httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as alice,
            httpx.AsyncClient(
                transport=transport, base_url="http://testserver"
            ) as bob,
        ):
            alice_csrf = await _login(alice, _ALICE_TOKEN)
            bob_csrf = await _login(bob, _BOB_TOKEN)
            conversation = await alice.post(
                "/api/conversations",
                json={},
                headers={"X-CSRF-Token": alice_csrf},
            )
            conversation_id = conversation.json()["id"]
            message = await alice.post(
                f"/api/conversations/{conversation_id}/messages",
                json={"prompt": "Alice private task"},
                headers={"X-CSRF-Token": alice_csrf},
            )
            assert message.status_code == 202
            task_id = message.json()["task_id"]
            await asyncio.wait_for(provider.blocked.wait(), timeout=2)

            # Alice can see her own data and stream.
            assert (await alice.get("/api/conversations")).json()
            assert (await alice.get(f"/api/tasks/{task_id}")).status_code == 200
            from app.api.events import prepare_event_stream

            alice_stream = await prepare_event_stream(
                task_manager=app.state.task_manager,
                event_bus=app.state.event_bus,
                task_id=task_id,
                owner_id="alice",
                max_per_owner=app.state.settings.max_sse_connections_per_user,
            )
            assert alice_stream.snapshot.task.id == task_id
            app.state.event_bus.unsubscribe(alice_stream.subscription)

            # Bob can never discover or mutate Alice's resources.
            assert (await bob.get("/api/conversations")).json() == []
            assert (
                await bob.get(f"/api/conversations/{conversation_id}")
            ).status_code == 404
            assert (await bob.get(f"/api/tasks/{task_id}")).status_code == 404
            assert (
                await bob.post(
                    f"/api/tasks/{task_id}/stop",
                    headers={"X-CSRF-Token": bob_csrf},
                )
            ).status_code == 404
            assert (
                await bob.post(
                    f"/api/tasks/{task_id}/instructions",
                    json={"content": "Hijack"},
                    headers={"X-CSRF-Token": bob_csrf},
                )
            ).status_code == 404
            assert (
                await bob.get(f"/api/tasks/{task_id}/events")
            ).status_code == 404

            provider.release.set()
            await app.state.coordinator.wait_for_idle(task_id, timeout=5)


async def test_auth_rate_limit_returns_429(tmp_path: Path) -> None:
    async with running_app(
        _settings(tmp_path, rate_limit_auth_attempts=2)
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            for _ in range(2):
                response = await client.post(
                    "/api/auth/login", json={"token": "wrong-token-value"}
                )
                assert response.status_code == 401
            response = await client.post(
                "/api/auth/login", json={"token": "wrong-token-value"}
            )
            assert response.status_code == 429
            assert response.headers["retry-after"]


def test_session_expiry_and_pruning() -> None:
    store = SessionStore()
    token, _ = store.create("alice", -1)
    assert store.get(token) is None
    assert store.active_count == 0

    token, _ = store.create("alice", 60)
    assert store.get(token) is not None
    store.delete(token)
    assert store.get(token) is None
    assert store.prune_expired() == 0
