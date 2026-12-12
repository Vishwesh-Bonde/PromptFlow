"""Conversation persistence and API tests."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.config import Settings
from app.database.repository import Repository
from app.services.ai_provider import ProviderError
from tests.helpers import ScriptedCall, ScriptedProvider, running_app

pytestmark = pytest.mark.anyio


def _settings(tmp_path) -> Settings:
    return Settings(_env_file=None, database_path=tmp_path / "conversations.db")


async def _wait_for_status(
    repository: Repository, task_id: str, statuses: set[str], *, timeout: float = 3.0
):
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        task = await repository.get_task(task_id)
        if task is not None and task.status.value in statuses:
            return task
        await asyncio.sleep(0.01)
    raise AssertionError(f"task {task_id} did not reach {statuses}")


async def test_create_list_and_get_conversation(tmp_path) -> None:
    provider = ScriptedProvider(calls=[ScriptedCall(chunks=("ok",))])
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            created = await client.post("/api/conversations", json={})
            assert created.status_code == 201
            conversation = created.json()
            assert conversation["title"] == "New chat"

            listed = await client.get("/api/conversations")
            assert listed.status_code == 200
            assert [item["id"] for item in listed.json()] == [conversation["id"]]

            detail = await client.get(f"/api/conversations/{conversation['id']}")
            assert detail.status_code == 200
            body = detail.json()
            assert body["conversation"]["id"] == conversation["id"]
            assert body["messages"] == []
            assert body["active_task_id"] is None

            missing = await client.get("/api/conversations/does-not-exist")
            assert missing.status_code == 404


async def test_message_starts_task_and_commits_assistant_answer(tmp_path) -> None:
    provider = ScriptedProvider(
        calls=[ScriptedCall(chunks=("Hello", " ", "world"))]
    )
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            conversation = (await client.post("/api/conversations", json={})).json()

            sent = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "Say hello"},
            )
            assert sent.status_code == 202
            payload = sent.json()
            assert payload["conversation_id"] == conversation["id"]
            assert payload["status"] == "GENERATING"

            await _wait_for_status(
                app.state.repository, payload["task_id"], {"COMPLETED"}
            )

            detail = (
                await client.get(f"/api/conversations/{conversation['id']}")
            ).json()
            assert detail["conversation"]["title"] == "Say hello"
            assert [message["role"] for message in detail["messages"]] == [
                "user",
                "assistant",
            ]
            assert detail["messages"][0]["content"] == "Say hello"
            assert detail["messages"][1]["content"] == "Hello world"
            assert detail["active_task_id"] is None


async def test_second_message_rejected_while_generation_is_active(tmp_path) -> None:
    provider = ScriptedProvider(
        calls=[
            ScriptedCall(chunks=("first",), block_before_start=True),
            ScriptedCall(chunks=("second",)),
        ]
    )
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            conversation = (await client.post("/api/conversations", json={})).json()
            first = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "first"},
            )
            assert first.status_code == 202
            await asyncio.wait_for(provider.first_started.wait(), timeout=2)

            second = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "second"},
            )
            assert second.status_code == 409

            provider.release[0].set()
            await _wait_for_status(
                app.state.repository, first.json()["task_id"], {"COMPLETED"}
            )

            # Once the first turn is terminal a new message is allowed.
            third = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "third"},
            )
            assert third.status_code == 202


async def test_generation_failure_keeps_user_message_without_assistant(tmp_path) -> None:
    provider = ScriptedProvider(
        calls=[
            ScriptedCall(
                chunks=("partial",),
                error=ProviderError("boom", "The provider failed."),
            )
        ]
    )
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            conversation = (await client.post("/api/conversations", json={})).json()
            sent = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "will fail"},
            )
            await _wait_for_status(
                app.state.repository, sent.json()["task_id"], {"FAILED"}
            )

            detail = (
                await client.get(f"/api/conversations/{conversation['id']}")
            ).json()
            roles = [message["role"] for message in detail["messages"]]
            assert roles == ["user"]
            assert detail["messages"][0]["content"] == "will fail"


async def test_context_is_ordered_and_isolated_between_conversations(tmp_path) -> None:
    provider = ScriptedProvider(
        calls=[
            ScriptedCall(chunks=("A1 answer",)),
            ScriptedCall(chunks=("B1 answer",)),
            ScriptedCall(chunks=("A2 answer",)),
        ]
    )
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            conversation_a = (await client.post("/api/conversations", json={})).json()
            conversation_b = (await client.post("/api/conversations", json={})).json()

            a1 = await client.post(
                f"/api/conversations/{conversation_a['id']}/messages",
                json={"prompt": "A turn one"},
            )
            await _wait_for_status(
                app.state.repository, a1.json()["task_id"], {"COMPLETED"}
            )

            b1 = await client.post(
                f"/api/conversations/{conversation_b['id']}/messages",
                json={"prompt": "B turn one"},
            )
            await _wait_for_status(
                app.state.repository, b1.json()["task_id"], {"COMPLETED"}
            )

            a2 = await client.post(
                f"/api/conversations/{conversation_a['id']}/messages",
                json={"prompt": "A turn two"},
            )
            await _wait_for_status(
                app.state.repository, a2.json()["task_id"], {"COMPLETED"}
            )

    # The second conversation's request has no prior history.
    assert provider.requests[1].history == ()
    # The second turn in conversation A sees only A's committed history.
    history = provider.requests[2].history
    assert [(message.role, message.content) for message in history] == [
        ("user", "A turn one"),
        ("assistant", "A1 answer"),
    ]
    assert provider.requests[2].prompt == "A turn two"


async def test_existing_task_endpoint_still_works_without_conversation(tmp_path) -> None:
    provider = ScriptedProvider(calls=[ScriptedCall(chunks=("legacy",))])
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            created = await client.post("/api/tasks", json={"prompt": "legacy task"})
            assert created.status_code == 202
            task_id = created.json()["task_id"]

            snapshot = await client.get(f"/api/tasks/{task_id}")
            assert snapshot.status_code == 200
            assert snapshot.json()["task"]["id"] == task_id

            await _wait_for_status(app.state.repository, task_id, {"COMPLETED"})


async def test_blank_message_is_rejected(tmp_path) -> None:
    provider = ScriptedProvider(calls=[])
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            conversation = (await client.post("/api/conversations", json={})).json()
            response = await client.post(
                f"/api/conversations/{conversation['id']}/messages",
                json={"prompt": "   "},
            )
            assert response.status_code == 422


async def test_unknown_conversation_message_is_404(tmp_path) -> None:
    provider = ScriptedProvider(calls=[])
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            response = await client.post(
                "/api/conversations/nope/messages", json={"prompt": "hello"}
            )
            assert response.status_code == 404


async def test_concurrent_messages_create_at_most_one_active_generation(
    tmp_path,
) -> None:
    provider = ScriptedProvider(
        calls=[ScriptedCall(chunks=("only winner",), block_before_start=True)]
    )
    async with running_app(_settings(tmp_path), provider=provider) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            conversation = (await client.post("/api/conversations", json={})).json()
            endpoint = f"/api/conversations/{conversation['id']}/messages"

            responses = await asyncio.gather(
                *[
                    client.post(endpoint, json={"prompt": f"prompt {index}"})
                    for index in range(5)
                ]
            )
            statuses = sorted(response.status_code for response in responses)
            assert statuses == [202, 409, 409, 409, 409]

            active = await app.state.repository.get_active_task_for_conversation(
                conversation["id"]
            )
            assert active is not None
            await asyncio.wait_for(provider.first_started.wait(), timeout=2)
            assert len(provider.requests) == 1

            provider.release[0].set()
            await _wait_for_status(
                app.state.repository,
                active.id,
                {"COMPLETED"},
            )
            assert (
                await app.state.repository.get_active_task_for_conversation(
                    conversation["id"]
                )
                is None
            )

