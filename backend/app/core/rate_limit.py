from __future__ import annotations

import math
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Protocol

from fastapi import Depends, Request, status
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.errors import AppError


@dataclass(frozen=True)
class RateLimitResult:
    allowed: bool
    limit: int
    remaining: int
    retry_after_seconds: int


class RateLimiterBackend(Protocol):
    def hit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        db: Session | None = None,
    ) -> RateLimitResult: ...

    def reset(self) -> None: ...


class InMemoryRateLimiter:
    """Thread-safe fixed-window in-memory rate limiter."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[tuple[str, int], int] = {}

    def hit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        db: Session | None = None,
    ) -> RateLimitResult:
        now = time.time()
        window_id = int(now // window_seconds)
        window_end = (window_id + 1) * window_seconds
        retry_after = max(1, math.ceil(window_end - now))
        bucket_key = (key, window_id)

        with self._lock:
            # Opportunistic cleanup of stale buckets when map grows
            if len(self._buckets) > 4096:
                stale = [k for k in self._buckets if k[1] < window_id]
                for k in stale:
                    del self._buckets[k]

            count = self._buckets.get(bucket_key, 0) + 1
            self._buckets[bucket_key] = count

        allowed = count <= limit
        remaining = max(0, limit - count)
        return RateLimitResult(
            allowed=allowed,
            limit=limit,
            remaining=remaining,
            retry_after_seconds=retry_after if not allowed else 0,
        )

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


class PostgresRateLimiter:
    """PostgreSQL-backed fixed-window rate limiter for multi-process deployments."""

    def hit(
        self,
        key: str,
        limit: int,
        window_seconds: int,
        db: Session | None = None,
    ) -> RateLimitResult:
        from app.db.session import SessionLocal
        from app.models.rate_limit_entry import RateLimitEntry

        now = datetime.now(timezone.utc)
        epoch_sec = int(now.timestamp())
        window_start_sec = (epoch_sec // window_seconds) * window_seconds
        window_start = datetime.fromtimestamp(window_start_sec, tz=timezone.utc)
        expires_at = window_start + timedelta(seconds=window_seconds)
        retry_after = max(1, math.ceil((expires_at - now).total_seconds()))

        owns_session = db is None
        session = SessionLocal() if owns_session else db
        try:
            stmt = (
                pg_insert(RateLimitEntry)
                .values(
                    bucket_key=key,
                    window_start=window_start,
                    count=1,
                    expires_at=expires_at,
                )
                .on_conflict_do_update(
                    index_elements=["bucket_key", "window_start"],
                    set_={"count": RateLimitEntry.count + 1},
                )
                .returning(RateLimitEntry.count)
            )
            count = int(session.execute(stmt).scalar_one())
            if owns_session:
                session.commit()
            else:
                session.flush()
        finally:
            if owns_session:
                session.close()

        allowed = count <= limit
        return RateLimitResult(
            allowed=allowed,
            limit=limit,
            remaining=max(0, limit - count),
            retry_after_seconds=retry_after if not allowed else 0,
        )

    def reset(self) -> None:
        from app.db.session import SessionLocal
        from app.models.rate_limit_entry import RateLimitEntry

        with SessionLocal() as db:
            db.execute(delete(RateLimitEntry))
            db.commit()


_memory_backend = InMemoryRateLimiter()
_postgres_backend = PostgresRateLimiter()
_custom_backend: RateLimiterBackend | None = None


def set_rate_limiter_backend(backend: RateLimiterBackend | None) -> None:
    """Swap the rate limiter backend (for plugins, Redis later, or tests)."""
    global _custom_backend
    _custom_backend = backend


def get_rate_limiter_backend() -> RateLimiterBackend:
    if _custom_backend is not None:
        return _custom_backend
    if settings.RATE_LIMIT_BACKEND == "postgres":
        return _postgres_backend
    return _memory_backend


def _client_identifier(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


def rate_limit(scope: str, limit: int, window_seconds: int):
    """FastAPI dependency factory enforcing per-client rate limits on sensitive routes."""

    def dependency(request: Request) -> None:
        if not settings.RATE_LIMIT_ENABLED:
            return
        backend = get_rate_limiter_backend()
        key = f"{scope}:{_client_identifier(request)}"
        result = backend.hit(key, limit=limit, window_seconds=window_seconds)
        if not result.allowed:
            raise AppError(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Too many requests. Please try again later.",
                details={
                    "limit": result.limit,
                    "window_seconds": window_seconds,
                    "retry_after_seconds": result.retry_after_seconds,
                },
                headers={"Retry-After": str(result.retry_after_seconds)},
            )

    return Depends(dependency)
