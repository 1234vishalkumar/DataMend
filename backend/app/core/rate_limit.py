"""Lightweight in-memory sliding window rate limiter (swap with Redis in multi-node prod)."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Deque

from fastapi import HTTPException, Request, status

from app.core.config import get_settings


class SlidingWindowLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_seconds: int = 60) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            q = self._hits[key]
            while q and q[0] < cutoff:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Rate limit exceeded. Please retry shortly.",
                )
            q.append(now)


limiter = SlidingWindowLimiter()


def enforce_rate_limit(request: Request) -> None:
    settings = get_settings()
    if settings.APP_ENV == "test":
        return
    # Skip rate limiting for lightweight health/session checks
    if request.url.path in ("/health", f"{settings.API_V1_PREFIX}/auth/me"):
        return
    client_host = request.client.host if request.client else "unknown"
    parts = [p for p in request.url.path.split("/") if p]
    route_group = "/".join(parts[:3]) if len(parts) >= 3 else request.url.path
    limit = max(settings.RATE_LIMIT_PER_MINUTE, 600) if settings.APP_ENV == "development" else settings.RATE_LIMIT_PER_MINUTE
    limiter.check(f"{client_host}:{route_group}", limit)
