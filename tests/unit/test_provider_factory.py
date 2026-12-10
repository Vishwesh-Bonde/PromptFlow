"""Provider selection and configuration tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.services.factory import create_provider
from app.services.mock_provider import MockAIProvider
from app.services.openai_provider import OpenAIProvider


def test_mock_provider_is_the_default(tmp_path) -> None:
    settings = Settings(_env_file=None, database_path=tmp_path / "unused.db")

    provider = create_provider(settings)

    assert isinstance(provider, MockAIProvider)


def test_openai_provider_is_selected_when_configured(tmp_path) -> None:
    settings = Settings(
        _env_file=None,
        ai_provider="openai",
        openai_api_key="not-a-real-key",
        openai_model="not-a-real-model",
        database_path=tmp_path / "unused.db",
    )

    provider = create_provider(settings)

    assert isinstance(provider, OpenAIProvider)


def test_openai_provider_requires_an_api_key(tmp_path) -> None:
    with pytest.raises(ValidationError, match="OPENAI_API_KEY"):
        Settings(
            _env_file=None,
            ai_provider="openai",
            openai_model="not-a-real-model",
            database_path=tmp_path / "unused.db",
        )


def test_openai_provider_requires_a_model(tmp_path) -> None:
    with pytest.raises(ValidationError, match="OPENAI_MODEL"):
        Settings(
            _env_file=None,
            ai_provider="openai",
            openai_api_key="not-a-real-key",
            database_path=tmp_path / "unused.db",
        )
