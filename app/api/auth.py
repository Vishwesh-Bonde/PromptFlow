"""Authentication endpoints.

The configured access token is exchanged for an opaque cookie session. Bearer
tokens are also accepted directly by protected API routes. Browser state-changing
requests must include the session CSRF token in the configured header.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status

from app.config import Settings
from app.schemas.auth import AuthStatusResponse, LoginRequest, LogoutResponse
from app.security.auth import (
    DISABLED_USER_ID,
    Principal,
    SessionStore,
    authenticate_access_token,
    clear_session_cookie,
    require_principal,
    resolve_principal,
    set_session_cookie,
)
from app.security.rate_limit import RateLimitExceeded, RateLimiter

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


def _client_key(request: Request) -> str:
    client = request.client
    return f"auth:{client.host if client is not None else 'unknown'}"


@router.post("/login", response_model=AuthStatusResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> AuthStatusResponse:
    settings: Settings = request.app.state.settings
    response.headers["Cache-Control"] = "no-store"
    if not settings.auth_required:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authentication is not enabled on this server.",
        )

    limiter: RateLimiter = request.app.state.rate_limiter
    try:
        await limiter.check(
            _client_key(request),
            limit=settings.rate_limit_auth_attempts,
            window_seconds=settings.rate_limit_window_seconds,
        )
    except RateLimitExceeded as exc:
        logger.warning("Authentication rate limit exceeded for %s", _client_key(request))
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers={"Retry-After": str(exc.retry_after_seconds)},
        ) from None

    presented = payload.token.get_secret_value()
    user_id = authenticate_access_token(settings, presented)
    if user_id is None:
        logger.warning("Failed authentication attempt from %s", _client_key(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token.",
        )

    store: SessionStore = request.app.state.sessions
    token, record = store.create(user_id, settings.auth_session_ttl_seconds)
    set_session_cookie(response, token, settings)
    logger.info("Authentication succeeded for user %s", user_id)
    return AuthStatusResponse(
        authenticated=True,
        auth_required=True,
        user_id=user_id,
        csrf_token=record.csrf_token,
        expires_at=record.expires_at,
    )


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(request: Request, response: Response) -> AuthStatusResponse:
    settings: Settings = request.app.state.settings
    response.headers["Cache-Control"] = "no-store"
    principal = await resolve_principal(request)
    if not settings.auth_required:
        return AuthStatusResponse(
            authenticated=True,
            auth_required=False,
            user_id=DISABLED_USER_ID,
        )
    if principal is None:
        return AuthStatusResponse(authenticated=False, auth_required=True)
    return AuthStatusResponse(
        authenticated=True,
        auth_required=True,
        user_id=principal.user_id,
        csrf_token=principal.csrf_token,
        expires_at=principal.expires_at,
    )


@router.post("/logout", response_model=LogoutResponse)
async def logout(
    request: Request,
    response: Response,
    principal: Principal = Depends(require_principal),
) -> LogoutResponse:
    settings: Settings = request.app.state.settings
    if principal.session_token is not None:
        store: SessionStore = request.app.state.sessions
        store.delete(principal.session_token)
    clear_session_cookie(response, settings)
    response.headers["Cache-Control"] = "no-store"
    return LogoutResponse()
