from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.idempotency_key import IdempotencyKey


@dataclass(frozen=True)
class CachedIdempotentResponse:
    status_code: int
    body: Any


def compute_request_hash(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, default=str, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def lookup_idempotency(
    db: Session,
    *,
    scope: str,
    key: str,
    request_hash: str,
    user_id: int | None = None,
) -> CachedIdempotentResponse | None:
    """Check if an idempotency key was already processed.

    Raises 409 if the same key is reused with a different request payload or user.
    """
    row = db.execute(
        select(IdempotencyKey)
        .where(IdempotencyKey.scope == scope, IdempotencyKey.key == key)
        .with_for_update()
    ).scalar_one_or_none()
    if row is None:
        return None

    now = datetime.now(timezone.utc)
    expires_at = row.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        db.delete(row)
        db.flush()
        return None

    if row.request_hash != request_hash or (user_id is not None and row.user_id != user_id):
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="IDEMPOTENCY_KEY_CONFLICT",
            message="Idempotency key was already used with a different request payload",
        )

    return CachedIdempotentResponse(
        status_code=row.response_status,
        body=row.response_body,
    )


def save_idempotency(
    db: Session,
    *,
    scope: str,
    key: str,
    request_hash: str,
    response_status: int,
    response_body: Any,
    user_id: int | None = None,
    ttl_hours: int = 24,
) -> IdempotencyKey:
    """Persist an idempotency outcome inside the caller's transaction."""
    row = IdempotencyKey(
        scope=scope,
        key=key,
        user_id=user_id,
        request_hash=request_hash,
        response_status=response_status,
        response_body=response_body,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=ttl_hours),
    )
    db.add(row)
    return row


def purge_expired_idempotency_keys(db: Session) -> int:
    result = db.execute(
        delete(IdempotencyKey).where(IdempotencyKey.expires_at < datetime.now(timezone.utc))
    )
    db.commit()
    return result.rowcount
