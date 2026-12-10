"""Static UI integration checks (no browser automation).

These tests verify that the frontend shell and its ES modules are served by the
existing FastAPI app and that core API endpoints used by the UI still work.
They do not replace manual browser verification for EventSource/runtime behavior.
"""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.anyio


async def test_frontend_module_assets_are_served(
    app_client: tuple[httpx.AsyncClient, FastAPI],
) -> None:
    client, _ = app_client

    for path, marker in [
        ("/static/js/api.js", "export function createTask"),
        ("/static/js/api.js", "export function createConversation"),
        ("/static/js/state.js", "export const state"),
        ("/static/js/events.js", "export function connectTaskEvents"),
        ("/static/js/render.js", "export function render"),
        ("/static/js/render.js", "function renderMarkdown"),
        ("/static/js/ui.js", "export async function initApp"),
    ]:
        response = await client.get(path)
        assert response.status_code == 200, path
        assert "javascript" in response.headers["content-type"], path
        assert marker in response.text, path


async def test_ui_api_contracts_used_by_frontend(
    app_client: tuple[httpx.AsyncClient, FastAPI],
) -> None:
    client, _ = app_client

    health = await client.get("/api/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    created = await client.post("/api/tasks", json={"prompt": "Build a frontend smoke test"})
    assert created.status_code == 202
    task = created.json()
    assert "task_id" in task
    assert task["status"] in {"GENERATING", "COMPLETED"}
    assert isinstance(task["generation_version"], int)

    snapshot = await client.get(f"/api/tasks/{task['task_id']}")
    assert snapshot.status_code == 200
    body = snapshot.json()
    assert body["task"]["id"] == task["task_id"]
    assert "working_draft" in body
    assert "committed_answer" in body["task"]
    assert "instructions" in body
    assert "events" in body
    assert "working_draft_generation_version" in body
    assert "working_draft_generation_status" in body

    invalid_instruction = await client.post(
        f"/api/tasks/{task['task_id']}/instructions",
        json={"content": "", "client_instruction_id": "bad"},
    )
    assert invalid_instruction.status_code == 422


async def test_conversation_contracts_used_by_frontend(
    app_client: tuple[httpx.AsyncClient, FastAPI],
) -> None:
    client, _ = app_client

    created = await client.post("/api/conversations", json={})
    assert created.status_code == 201
    conversation = created.json()
    assert conversation["title"] == "New chat"

    listed = await client.get("/api/conversations")
    assert listed.status_code == 200
    assert any(item["id"] == conversation["id"] for item in listed.json())

    sent = await client.post(
        f"/api/conversations/{conversation['id']}/messages",
        json={"prompt": "Hello from the chat shell"},
    )
    assert sent.status_code == 202
    payload = sent.json()
    assert payload["conversation_id"] == conversation["id"]
    assert payload["task_id"]

    detail = await client.get(f"/api/conversations/{conversation['id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["conversation"]["id"] == conversation["id"]
    assert body["conversation"]["title"] == "Hello from the chat shell"
    assert body["messages"][0]["role"] == "user"
    assert body["messages"][0]["content"] == "Hello from the chat shell"
    assert "active_task_id" in body
    assert "active_task" in body
