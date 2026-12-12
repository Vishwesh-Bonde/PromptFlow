"""Authentication request and response schemas."""

from __future__ import annotations

from pydantic import BaseModel, Field, SecretStr


class LoginRequest(BaseModel):
    token: SecretStr = Field(min_length=1, max_length=512)


class AuthStatusResponse(BaseModel):
    authenticated: bool
    auth_required: bool
    user_id: str | None = None
    csrf_token: str | None = None
    expires_at: float | None = None


class LogoutResponse(BaseModel):
    authenticated: bool = False
