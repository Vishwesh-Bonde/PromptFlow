"""Static frontend serving and shell tests."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

pytestmark = pytest.mark.anyio


async def test_index_serves_chat_shell(
    app_client: tuple[httpx.AsyncClient, FastAPI],
) -> None:
    client, _ = app_client

    response = await client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "PromptFlow" in response.text
    assert "How can I help you today?" in response.text
    assert "New chat" in response.text
    assert "Message PromptFlow" in response.text
    assert 'id="sidebar"' in response.text
    assert 'id="new-chat-button"' in response.text
    assert 'id="conversation-list"' in response.text
    assert 'id="empty-state"' in response.text
    assert 'id="message-list"' in response.text
    assert 'id="composer-form"' in response.text
    assert 'id="composer-input"' in response.text
    assert 'id="send-button"' in response.text
    assert 'id="stop-button"' in response.text
    assert 'id="toast-region"' in response.text
    # The browser must never receive an API-key input or secret placeholder.
    assert "OPENAI_API_KEY" not in response.text
    assert "api-key" not in response.text.lower()


async def test_static_assets_are_served(
    app_client: tuple[httpx.AsyncClient, FastAPI],
) -> None:
    client, _ = app_client

    css = await client.get("/static/styles.css")
    assert css.status_code == 200
    assert "text/css" in css.headers["content-type"]
    assert ".sidebar" in css.text
    assert ".message-list" in css.text
    assert ".message-user" in css.text
    assert ".composer" in css.text
    assert ".workspace" not in css.text

    js = await client.get("/static/app.js")
    assert js.status_code == 200
    assert "javascript" in js.headers["content-type"]
    assert "initApp" in js.text
