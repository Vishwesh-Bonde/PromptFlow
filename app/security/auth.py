"""Session-based authentication for the single-process PromptFlow application.

Access tokens are configured in the environment and exchanged for an opaque,
HttpOnly session cookie. Sessions live only in this process; restarting the app
signs everyone out. That is an intentional trade-off for the current
single-worker architecture and is documented in docs/security.md.

When AUTH_REQUIRED=false the middleware dependency returns a local development
principal. Production startup refuses to run without authentication enabled.
"""

from __future__ import annotations

import hmac
import logging
import secrets
import time
from dataclasses import dataclass
from typing import Literal

from fastapi import HTTPException, Request, Response, status

from app.config import Settings

logger = logging.getLogger(__name__)

DISABLED_USER_ID = "local"
UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class AuthConfigurationError(RuntimeError):
    """Raised when authentication configuration is internally inconsistent."""


@dataclass(frozen=True, slots=True)
class SessionRecord:
    user_id: str
    csrf_token: str
    expires_at: float


@dataclass(frozen=True, slots=True)
class Principal:
    user_id: str
    auth_method: Literal["session", "bearer", "disabled"]
    session_token: str | None = None
    csrf_token: str | None = None
    expires_at: float | None = None


class SessionStore:
    """Opaque in-memory sessions with absolute expiry."""

    def __init__(self) -> None:
        self._sessions: dict[str, SessionRecord] = {}

    def create(self, user_id: str, ttl_seconds: int) -> tuple[str, SessionRecord]:
        self.prune_expired()
        token = secrets.token_urlsafe(48)
        record = SessionRecord(
            user_id=user_id,
            csrf_token=secrets.token_urlsafe(32),
            expires_at=time.time() + ttl_seconds,
        )
        self._sessions[token] = record
        return token, record

    def get(self, token: str) -> SessionRecord | None:
        record = self._sessions.get(token)
        if record is None:
            return None
        if record.expires_at <= time.time():
            self._sessions.pop(token, None)
            return None
        return record

    def delete(self, token: str) -> None:
        self._sessions.pop(token, None)

    def prune_expired(self) -> int:
        now = time.time()
        expired = [
            token
            for token, record in self._sessions.items()
            if record.expires_at <= now
        ]
        for token in expired:
            self._sessions.pop(token, None)
        return len(expired)

    @property
    def active_count(self) -> int:
        return len(self._sessions)


def authenticate_access_token(settings: Settings, presented: str) -> str | None:
    """Constant-time comparison against every configured token.

    Iterating all configured tokens avoids leaking which users exist through
    timing. The configured mapping is user id -> SecretStr token.
    """
    if not presented:
        return None
    matched_user: str | None = None
    for user_id, configured in settings.auth_tokens.items():
        if hmac.compare_digest(presented, configured.get_secret_value()):
            matched_user = user_id
    return matched_user


def _bearer_token(request: Request) -> str | None:
    header = request.headers.get("authorization")
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        return None
    return value.strip()


async def resolve_principal(request: Request) -> Principal | None:
    settings: Settings = request.app.state.settings
    if not settings.auth_required:
        return Principal(user_id=DISABLED_USER_ID, auth_method="disabled")

    bearer = _bearer_token(request)
    if bearer is not None:
        user_id = authenticate_access_token(settings, bearer)
        if user_id is not None:
            return Principal(user_id=user_id, auth_method="bearer")
        logger.warning(
            "Rejected invalid bearer authentication for %s",
            request.url.path,
        )

    session_token = request.cookies.get(settings.auth_cookie_name)
    if session_token:
        store: SessionStore = request.app.state.sessions
        record = store.get(session_token)
        if record is not None:
            return Principal(
                user_id=record.user_id,
                auth_method="session",
                session_token=session_token,
                csrf_token=record.csrf_token,
                expires_at=record.expires_at,
            )
        logger.info("Rejected expired or unknown session cookie")
    return None


async def require_principal(request: Request) -> Principal:
    principal = await resolve_principal(request)
    if principal is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    settings: Settings = request.app.state.settings
    if principal.auth_method == "session" and request.method in UNSAFE_METHODS:
        presented = request.headers.get(settings.csrf_header_name, "")
        expected = principal.csrf_token or ""
        if not presented or not hmac.compare_digest(presented, expected):
            logger.warning(
                "Rejected session request without valid CSRF token for %s",
                request.url.path,
            )
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="CSRF validation failed.",
            )
    return principal


def set_session_cookie(response: Response, token: str, settings: Settings) -> None:
    response.set_cookie(
        key=settings.auth_cookie_name,
        value=token,
        max_age=settings.auth_session_ttl_seconds,
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
        path="/",
    )


def clear_session_cookie(response: Response, settings: Settings) -> None:
    response.delete_cookie(
        key=settings.auth_cookie_name,
        path="/",
        httponly=True,
        secure=settings.auth_cookie_secure,
        samesite="lax",
    )
