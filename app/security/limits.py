"""Shared request throttling and concurrency guard helpers."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import HTTPException, Request, status

from app.core.principal import PrincipalLike
from app.database.repository import Repository
from app.security.rate_limit import RateLimitExceeded, RateLimiter


def _limiter(request: Request) -> RateLimiter:
    return request.app.state.rate_limiter


def _retry_headers(exc: RateLimitExceeded) -> dict[str, str]:
    return {"Retry-After": str(exc.retry_after_seconds)}


async def enforce_rate_limit(
    request: Request,
    *,
    bucket: str,
    subject: str,
    limit: int,
) -> None:
    settings = request.app.state.settings
    try:
        await _limiter(request).check(
            f"{bucket}:{subject}",
            limit=limit,
            window_seconds=settings.rate_limit_window_seconds,
        )
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=str(exc),
            headers=_retry_headers(exc),
        ) from None


async def enforce_generation_admission(
    request: Request,
    repository: Repository,
    principal: PrincipalLike,
) -> None:
    settings = request.app.state.settings
    await enforce_rate_limit(
        request,
        bucket="generation-request",
        subject=principal.user_id,
        limit=settings.rate_limit_generation_requests,
    )

    active_global = await repository.count_active_tasks()
    if active_global >= settings.max_concurrent_generations:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="The server is at its active generation limit. Try again shortly.",
            headers={"Retry-After": "5"},
        )

    active_for_user = await repository.count_active_tasks(owner_id=principal.user_id)
    if active_for_user >= settings.max_active_generations_per_user:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="You have reached your active generation limit.",
            headers={"Retry-After": "5"},
        )

    day = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    try:
        await _limiter(request).check(
            f"generation-quota:{principal.user_id}:{day}",
            limit=settings.generation_quota_per_day,
            window_seconds=86_400,
        )
    except RateLimitExceeded as exc:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily generation quota reached.",
            headers=_retry_headers(exc),
        ) from None
