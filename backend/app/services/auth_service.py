import uuid
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.security import (
    build_refresh_token,
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    verify_password,
)
from app.models.customer_profile import CustomerProfile
from app.models.refresh_session import RefreshSession
from app.models.role import Role
from app.models.user import User
from app.schemas.auth import RegisterRequest, TokenPair


def _unauthorized(detail: str) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail=detail,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _aware(dt: datetime) -> datetime:
    """Some databases (SQLite) return naive datetimes; treat them as UTC."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def authenticate(db: Session, email: str, password: str) -> User | None:
    user = db.execute(
        select(User).where(User.email == email.strip().lower())
    ).scalar_one_or_none()
    if user is None or not verify_password(password, user.hashed_password):
        return None
    return user


def register(db: Session, data: RegisterRequest) -> User:
    """Public shopper self-registration. Always assigns the `customer` role."""
    email = data.email.strip().lower()
    if db.execute(select(User.id).where(User.email == email)).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")

    customer_role = db.execute(
        select(Role).where(Role.name == "customer")
    ).scalar_one_or_none()
    roles = [customer_role] if customer_role is not None else []

    user = User(
        email=email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        roles=roles,
    )
    db.add(user)
    db.flush()

    db.add(CustomerProfile(user_id=user.id, phone=data.phone))
    db.commit()
    db.refresh(user)
    return user


def login(db: Session, email: str, password: str) -> TokenPair:
    user = authenticate(db, email, password)
    if user is None or not user.is_active:
        raise _unauthorized("Incorrect email or password")

    family_id = uuid.uuid4().hex  # a new session per login
    issued = create_refresh_token(user.id, family_id)
    db.add(
        RefreshSession(
            family_id=family_id,
            user_id=user.id,
            current_jti=issued.jti,
            rotated_at=issued.issued_at,
            expires_at=issued.expires_at,
        )
    )
    db.commit()
    return TokenPair(access_token=create_access_token(user.id), refresh_token=issued.token)


def _within_grace(session: RefreshSession, jti: str) -> bool:
    if settings.REFRESH_GRACE_SECONDS <= 0:
        return False
    if session.previous_jti is None or session.previous_jti != jti:
        return False
    age = datetime.now(timezone.utc) - _aware(session.rotated_at)
    return age <= timedelta(seconds=settings.REFRESH_GRACE_SECONDS)


def refresh(db: Session, refresh_token: str) -> TokenPair:
    """Rotate the refresh token.

    - presented == current      -> rotate: issue a new pair
    - presented == previous and rotated moments ago (grace window)
                                -> a lost response or a concurrent call: re-send the
                                   current token (identical string) with a new access token
    - anything else             -> an old token was replayed: end the session
    """
    try:
        claims = decode_token(refresh_token)
    except jwt.PyJWTError:
        raise _unauthorized("Invalid refresh token")

    family_id, jti = claims.get("sid"), claims.get("jti")
    if claims.get("type") != "refresh" or not family_id or not jti:
        raise _unauthorized("Invalid refresh token")

    # Row lock: concurrent refreshes of one session are handled one at a time
    session = db.execute(
        select(RefreshSession)
        .where(RefreshSession.family_id == family_id)
        .with_for_update()
    ).scalar_one_or_none()
    if session is None: 
        raise _unauthorized("Invalid refresh token")

    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        db.delete(session)
        db.commit()
        raise _unauthorized("Invalid refresh token")

    if jti == session.current_jti:
        issued = create_refresh_token(user.id, family_id)
        session.previous_jti = session.current_jti
        session.current_jti = issued.jti
        session.rotated_at = issued.issued_at
        session.expires_at = issued.expires_at
        db.commit()
        return TokenPair(
            access_token=create_access_token(user.id), refresh_token=issued.token
        )

    if _within_grace(session, jti):
        current = build_refresh_token(
            user.id,
            family_id,
            session.current_jti,
            _aware(session.rotated_at),
            _aware(session.expires_at),
        )
        return TokenPair(access_token=create_access_token(user.id), refresh_token=current)

    # Replay of an old token: it may be stolen, so end the whole session
    db.delete(session)
    db.commit()
    raise _unauthorized("Refresh token reuse detected")


def logout(db: Session, refresh_token: str) -> None:
    """End the session this refresh token belongs to. Safe to call twice."""
    try:
        claims = decode_token(refresh_token)
    except jwt.PyJWTError:
        return
    family_id = claims.get("sid")
    if family_id:
        db.execute(delete(RefreshSession).where(RefreshSession.family_id == family_id))
        db.commit()


def revoke_all_for_user(db: Session, user_id: int) -> None:
    """End every session of a user. Does not commit: the caller's transaction does."""
    db.execute(delete(RefreshSession).where(RefreshSession.user_id == user_id))


def logout_all(db: Session, user_id: int) -> None:
    revoke_all_for_user(db, user_id)
    db.commit()


def purge_expired_sessions(db: Session) -> int:
    """Housekeeping for abandoned sessions. Returns how many were deleted."""
    result = db.execute(
        delete(RefreshSession).where(RefreshSession.expires_at < datetime.now(timezone.utc))
    )
    db.commit()
    return result.rowcount