"""Small in-process fixed-window rate limiter.

PromptFlow is intentionally a single-process application. This limiter is not
shared between workers or replicas, so production deployments must run exactly
one Uvicorn worker unless a shared limiter is added later. The implementation is
deliberately dependency-free and releases no external resources.
"""

from __future__ import annotations

import asyncio
import time
from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class RateLimitExceeded(Exception):
    retry_after_seconds: int

    def __str__(self) -> str:
        return "Too many requests. Try again later."


class RateLimiter:
    """Fixed-window limiter keyed by an opaque caller-provided string."""

    def __init__(self, *, max_keys: int = 50_000) -> None:
        self._events: dict[str, deque[float]] = {}
        self._lock = asyncio.Lock()
        self._max_keys = max_keys

    async def check(self, key: str, *, limit: int, window_seconds: float) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        async with self._lock:
            if key not in self._events and len(self._events) >= self._max_keys:
                # Bound memory from many client addresses. A bucket is safe to
                # evict only when its newest event is older than every supported
                # window (the daily quota uses 86,400 seconds). If no bucket is
                # stale, fail closed for new keys instead of growing forever.
                stale_cutoff = now - 86_400
                stale = [
                    candidate
                    for candidate, events in self._events.items()
                    if not events or events[-1] <= stale_cutoff
                ]
                for candidate in stale:
                    self._events.pop(candidate, None)
                if len(self._events) >= self._max_keys:
                    raise RateLimitExceeded(retry_after_seconds=60)
            bucket = self._events.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= limit:
                retry_after = max(1, int(window_seconds - (now - bucket[0])) + 1)
                raise RateLimitExceeded(retry_after_seconds=retry_after)
            bucket.append(now)

    async def reset(self, key: str) -> None:
        async with self._lock:
            self._events.pop(key, None)

    async def prune(self, *, older_than_seconds: float = 86_400) -> None:
        """Drop empty/stale buckets; safe to call from a maintenance loop."""
        cutoff = time.monotonic() - older_than_seconds
        async with self._lock:
            stale = [
                key
                for key, bucket in self._events.items()
                if not bucket or bucket[-1] <= cutoff
            ]
            for key in stale:
                self._events.pop(key, None)

    @property
    def tracked_keys(self) -> int:
        return len(self._events)
