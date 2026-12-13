import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import jwt
from pwdlib import PasswordHash

from app.core.config import settings

password_hasher = PasswordHash.recommended()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    return password_hasher.verify(plain_password, hashed_password)


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _encode(
    subject: str | int,
    token_type: str,
    jti: str,
    issued_at: datetime,
    expires_at: datetime,
    extra: dict | None = None,
) -> str:
    payload = {
        "sub": str(subject),
        "type": token_type,  
        "iat": issued_at,
        "exp": expires_at,
        "jti": jti,
    }
    if extra:
        payload.update(extra)
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(subject: str | int) -> str:
    now = _now()
    return _encode(
        subject,
        "access",
        uuid.uuid4().hex,
        now,
        now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
    )


@dataclass(frozen=True)
class IssuedToken:
    token: str
    jti: str
    issued_at: datetime
    expires_at: datetime


def build_refresh_token(
    subject: str | int,
    family_id: str,
    jti: str,
    issued_at: datetime,
    expires_at: datetime,
) -> str:
    """Deterministic: the same inputs always give the same token string.

    This lets the server re-send the current refresh token to a client whose
    refresh response was lost, without having to store the token itself.
    """
    return _encode(subject, "refresh", jti, issued_at, expires_at, {"sid": family_id})


def create_refresh_token(subject: str | int, family_id: str) -> IssuedToken:
    issued_at = _now()
    expires_at = issued_at + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS)
    jti = uuid.uuid4().hex
    token = build_refresh_token(subject, family_id, jti, issued_at, expires_at)
    return IssuedToken(token=token, jti=jti, issued_at=issued_at, expires_at=expires_at)


def decode_token(token: str) -> dict:
    """Decode and verify a JWT. Raises jwt.PyJWTError if invalid or expired."""
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])