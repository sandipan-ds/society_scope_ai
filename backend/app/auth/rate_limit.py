"""In-memory sliding-window rate limiter for single-instance protection.

Protects public/costly endpoints (/auth/login, /chat/query, /admin/documents/upload)
from brute-force password guessing and automated quota exhaustion without requiring
external Redis infrastructure.
"""
from __future__ import annotations

from collections import defaultdict, deque
import threading
import time
from typing import Callable

from fastapi import HTTPException, Request, status

from app.config.settings import get_settings


class SlidingWindowLimiter:
    """Thread-safe 60-second sliding-window limiter keyed by (bucket, client_ip)."""

    def __init__(self, window_seconds: int = 60) -> None:
        self.window_seconds = window_seconds
        self._hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()

    def check(self, bucket: str, key: str, limit: int) -> None:
        if limit <= 0:
            return
        now = time.monotonic()
        cutoff = now - self.window_seconds
        with self._lock:
            q = self._hits[(bucket, key)]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= limit:
                retry_after = max(1, int(self.window_seconds - (now - q[0])) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail="Too many requests. Please slow down.",
                    headers={"Retry-After": str(retry_after)},
                )
            q.append(now)


rate_limiter = SlidingWindowLimiter(window_seconds=60)


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For", "").strip()
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


def _limit_for_bucket(bucket: str) -> int:
    s = get_settings()
    if not s.rate_limit_enabled:
        return 0
    return {
        "login": s.rate_limit_login_per_min,
        "chat": s.rate_limit_chat_per_min,
        "upload": s.rate_limit_upload_per_min,
    }.get(bucket, 0)


def rate_limit(bucket: str) -> Callable[[Request], None]:
    """Return a FastAPI dependency enforcing `bucket` limits per minute."""

    def _dependency(request: Request) -> None:
        limit = _limit_for_bucket(bucket)
        if limit > 0:
            rate_limiter.check(bucket, _client_key(request), limit)

    return _dependency
