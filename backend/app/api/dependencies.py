from collections.abc import Iterator
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, Query, Request, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.config import settings
from app.core.errors import get_request_id
from app.core.permissions import Permission
from app.core.security import decode_token
from app.db.session import SessionLocal
from app.models.role import Role
from app.models.user import User

oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{settings.API_V1_PREFIX}/auth/login")
oauth2_scheme_optional = OAuth2PasswordBearer(
    tokenUrl=f"{settings.API_V1_PREFIX}/auth/login",
    auto_error=False,
)


def get_db() -> Iterator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


DbSession = Annotated[Session, Depends(get_db)]


def _resolve_user_from_token(db: Session, token: str) -> User | None:
    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            return None
        user_id = int(payload["sub"])
    except (jwt.PyJWTError, KeyError, ValueError):
        return None

    user = db.execute(
        select(User)
        .where(User.id == user_id)
        .options(selectinload(User.roles).selectinload(Role.permissions))
    ).scalar_one_or_none()

    if user is None or not user.is_active:
        return None
    return user


def get_current_user(
    db: DbSession,
    token: Annotated[str, Depends(oauth2_scheme)],
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Could not validate credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    user = _resolve_user_from_token(db, token)
    if user is None:
        raise credentials_error
    return user


def get_optional_current_user(
    db: DbSession,
    token: Annotated[str | None, Depends(oauth2_scheme_optional)],
) -> User | None:
    if not token:
        return None
    return _resolve_user_from_token(db, token)


CurrentUser = Annotated[User, Depends(get_current_user)]
OptionalCurrentUser = Annotated[User | None, Depends(get_optional_current_user)]


def has_permissions(user: User, *required: Permission) -> bool:
    """True if the user is a superuser or holds ALL listed permissions."""
    if user.is_superuser:
        return True
    granted = {perm.name for role in user.roles for perm in role.permissions}
    return all(p.value in granted for p in required)


def require_permission(*required: Permission):
    """Dependency factory: user must hold ALL listed permissions."""

    def checker(user: CurrentUser) -> User:
        if not has_permissions(user, *required):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Not enough permissions",
            )
        return user

    return checker


def get_client_ip(request: Request) -> str | None:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else None


def get_req_id(request: Request) -> str | None:
    return get_request_id(request)


ClientIp = Annotated[str | None, Depends(get_client_ip)]
RequestId = Annotated[str | None, Depends(get_req_id)]


class PaginationParams:
    def __init__(
        self,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ) -> None:
        self.page = page
        self.page_size = page_size


Pagination = Annotated[PaginationParams, Depends()]
