"""HTTP hardening tests: body limits, host validation, headers, and settings."""

from __future__ import annotations

from pathlib import Path

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from tests.helpers import running_app

pytestmark = pytest.mark.anyio


def _settings(tmp_path: Path, **overrides) -> Settings:
    values = {"database_path": tmp_path / "security.db"}
    values.update(overrides)
    return Settings(_env_file=None, **values)


async def test_oversized_body_is_rejected_before_parsing(tmp_path: Path) -> None:
    async with running_app(
        _settings(tmp_path, max_request_body_bytes=1024)
    ) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.post(
                "/api/conversations",
                content=b"x" * 2048,
                headers={"Content-Type": "application/json"},
            )
            assert response.status_code == 413
            assert response.json()["detail"] == "Request body too large."
            assert response.headers["x-content-type-options"] == "nosniff"
            assert response.headers["x-request-id"]


async def test_security_headers_are_present(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            response = await client.get("/api/health/live")
            assert response.status_code == 200
            assert response.headers["x-frame-options"] == "DENY"
            assert response.headers["referrer-policy"] == "no-referrer"
            assert "default-src 'self'" in response.headers[
                "content-security-policy"
            ]


async def test_untrusted_host_is_rejected(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://evil.example"
        ) as client:
            response = await client.get("/api/health/live")
            assert response.status_code == 400


async def test_docs_can_be_disabled(tmp_path: Path) -> None:
    async with running_app(_settings(tmp_path, enable_docs=False)) as app:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://testserver"
        ) as client:
            assert (await client.get("/docs")).status_code == 404
            assert (await client.get("/openapi.json")).status_code == 404


def test_production_requires_authentication_and_secure_cookies() -> None:
    with pytest.raises(ValidationError):
        Settings(_env_file=None, environment="production")
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            environment="production",
            auth_required=True,
            auth_tokens={"owner": "x" * 32},
        )
    settings = Settings(
        _env_file=None,
        environment="production",
        auth_required=True,
        auth_tokens={"owner": "x" * 32},
        auth_cookie_secure=True,
    )
    assert settings.auth_required is True


def test_short_auth_tokens_are_rejected() -> None:
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            auth_required=True,
            auth_tokens={"owner": "too-short"},
        )
