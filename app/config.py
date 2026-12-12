"""Application configuration.

Every value can be supplied through an environment variable or a local `.env`
file. Tests construct ``Settings(_env_file=None, ...)`` so they never depend on
a developer's local file.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ProviderName = Literal["mock", "openai"]
EnvironmentName = Literal["development", "test", "production"]


class Settings(BaseSettings):
    """Validated runtime settings.

    The API key is wrapped in ``SecretStr`` so that accidental logging or a
    traceback containing the settings object cannot leak it.
    """

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    ai_provider: ProviderName = "mock"
    environment: EnvironmentName = "development"
    openai_api_key: SecretStr | None = None
    openai_model: str | None = None
    openai_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    openai_max_output_tokens: int = Field(default=2048, ge=64, le=100_000)
    conversation_history_limit: int = Field(default=20, ge=1, le=200)

    mock_stream_delay_ms: int = Field(default=40, ge=0, le=10_000)
    mock_stream_chunk_chars: int = Field(default=24, ge=1, le=2_000)
    mock_initial_delay_ms: int = Field(default=0, ge=0, le=60_000)
    mock_failure_after_chunks: int | None = Field(default=None, ge=0)

    database_path: Path = Path("./data/promptflow.db")
    instruction_debounce_ms: int = Field(default=250, ge=0, le=5_000)
    checkpoint_interval_ms: int = Field(default=500, ge=50, le=60_000)

    max_prompt_chars: int = Field(default=12_000, ge=1, le=100_000)
    max_instruction_chars: int = Field(default=6_000, ge=1, le=100_000)
    max_context_chars: int = Field(default=120_000, ge=1_000, le=2_000_000)
    max_instructions_per_task: int = Field(default=100, ge=1, le=10_000)

    provider_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    cancellation_timeout_seconds: float = Field(default=5.0, gt=0, le=60)

    sse_queue_size: int = Field(default=256, ge=16, le=10_000)
    sse_heartbeat_seconds: float = Field(default=15.0, gt=0, le=120)

    auth_required: bool = False
    # user id -> access token. Tokens are secrets and are never logged.
    auth_tokens: dict[str, SecretStr] = Field(default_factory=dict)
    auth_session_ttl_seconds: int = Field(default=28_800, ge=300, le=604_800)
    auth_cookie_secure: bool = False
    auth_cookie_name: str = "promptflow_session"
    csrf_header_name: str = "X-CSRF-Token"

    trusted_hosts: list[str] = Field(
        default_factory=lambda: ["localhost", "127.0.0.1", "testserver"]
    )
    cors_allowed_origins: list[str] = Field(default_factory=list)
    https_only: bool = False
    enable_docs: bool = True
    max_request_body_bytes: int = Field(default=262_144, ge=1024, le=10_485_760)
    max_concurrent_generations: int = Field(default=8, ge=1, le=10_000)
    max_active_generations_per_user: int = Field(default=4, ge=1, le=1_000)
    max_sse_connections_per_user: int = Field(default=8, ge=1, le=1_000)
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_generation_requests: int = Field(default=20, ge=1, le=10_000)
    rate_limit_instruction_requests: int = Field(default=60, ge=1, le=10_000)
    rate_limit_conversation_requests: int = Field(default=30, ge=1, le=10_000)
    rate_limit_auth_attempts: int = Field(default=10, ge=1, le=1_000)
    generation_quota_per_day: int = Field(default=500, ge=1, le=1_000_000)

    @model_validator(mode="after")
    def _validate_selected_provider(self) -> "Settings":
        if self.ai_provider == "openai":
            key = self.openai_api_key.get_secret_value() if self.openai_api_key else ""
            if not key.strip():
                raise ValueError("OPENAI_API_KEY must be set when AI_PROVIDER=openai")
            if not (self.openai_model or "").strip():
                raise ValueError("OPENAI_MODEL must be set when AI_PROVIDER=openai")
        return self

    @model_validator(mode="after")
    def _validate_security_settings(self) -> "Settings":
        if self.auth_required:
            if not self.auth_tokens:
                raise ValueError(
                    "AUTH_TOKENS must define at least one user when AUTH_REQUIRED=true"
                )
            for user_id, token in self.auth_tokens.items():
                if not user_id.strip():
                    raise ValueError("AUTH_TOKENS user ids must not be blank")
                if len(token.get_secret_value()) < 24:
                    raise ValueError(
                        "Each AUTH_TOKENS value must be at least 24 characters"
                    )
            if self.auth_cookie_name.strip() == "":
                raise ValueError("AUTH_COOKIE_NAME must not be blank")
        if self.environment == "production":
            if not self.auth_required:
                raise ValueError(
                    "AUTH_REQUIRED must be true when ENVIRONMENT=production"
                )
            if not self.auth_cookie_secure:
                raise ValueError(
                    "AUTH_COOKIE_SECURE must be true when ENVIRONMENT=production"
                )
            if "*" in self.trusted_hosts:
                raise ValueError("Wildcard trusted hosts are not allowed in production")
            if "*" in self.cors_allowed_origins:
                raise ValueError("Wildcard CORS origins are not allowed in production")
        return self

    def ensure_database_directory(self) -> None:
        """Create the parent directory for the SQLite file if it is missing."""
        self.database_path.parent.mkdir(parents=True, exist_ok=True)


def load_settings() -> Settings:
    """Load settings from the environment and optional `.env` file."""
    return Settings()
