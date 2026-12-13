from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordRequestForm

from app.api.dependencies import CurrentUser, DbSession
from app.core.config import settings
from app.core.errors import error_response
from app.core.rate_limit import rate_limit
from app.schemas.auth import RefreshRequest, RegisterRequest, TokenPair
from app.schemas.user import UserRead
from app.services import auth_service

router = APIRouter()

# The cookie is only sent to the auth routes, never to the rest of the API.
COOKIE_PATH = f"{settings.API_V1_PREFIX}/auth"

RefreshCookie = Annotated[str | None, Cookie(alias=settings.REFRESH_COOKIE_NAME)]


def _set_refresh_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        value=token,
        max_age=settings.REFRESH_TOKEN_EXPIRE_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite=settings.COOKIE_SAMESITE,
        path=COOKIE_PATH,
    )


def _clear_refresh_cookie(response: Response) -> None:
    response.delete_cookie(
        key=settings.REFRESH_COOKIE_NAME,
        path=COOKIE_PATH,
        secure=settings.COOKIE_SECURE,
        httponly=True,
        samesite=settings.COOKIE_SAMESITE,
    )


def _deliver(response: Response, tokens: TokenPair) -> TokenPair:
    """Cookie mode: put the refresh token in an HttpOnly cookie and drop it from the body."""
    if not settings.REFRESH_COOKIE_ENABLED:
        return tokens
    assert tokens.refresh_token is not None
    _set_refresh_cookie(response, tokens.refresh_token)
    return TokenPair(access_token=tokens.access_token)  # refresh_token omitted


def _read_refresh_token(cookie: str | None, body: RefreshRequest | None) -> str | None:
    return cookie or (body.refresh_token if body else None)


@router.post(
    "/register",
    response_model=UserRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[rate_limit("auth:register", limit=10, window_seconds=60)],
)
def register(body: RegisterRequest, db: DbSession):
    """Public customer self-registration (assigns the `customer` role)."""
    return auth_service.register(db, body)


@router.post(
    "/login",
    response_model=TokenPair,
    response_model_exclude_none=True,
    dependencies=[rate_limit("auth:login", limit=20, window_seconds=60)],
)
def login(
    response: Response,
    db: DbSession,
    form_data: Annotated[OAuth2PasswordRequestForm, Depends()],
):
    """Form fields: `username` (the email) and `password`."""
    tokens = auth_service.login(db, form_data.username, form_data.password)
    return _deliver(response, tokens)


@router.post(
    "/refresh",
    response_model=TokenPair,
    response_model_exclude_none=True,
    dependencies=[rate_limit("auth:refresh", limit=30, window_seconds=60)],
)
def refresh(
    request: Request,
    response: Response,
    db: DbSession,
    refresh_cookie: RefreshCookie = None,
    body: RefreshRequest | None = None,
):
    token = _read_refresh_token(refresh_cookie, body)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    try:
        tokens = auth_service.refresh(db, token)
    except HTTPException as exc:
        if not settings.REFRESH_COOKIE_ENABLED or exc.status_code != status.HTTP_401_UNAUTHORIZED:
            raise
        # The session is dead: remove the useless cookie from the browser using the unified error format.
        error = error_response(
            status_code=exc.status_code,
            code="UNAUTHORIZED",
            message=exc.detail if isinstance(exc.detail, str) else "Unauthorized",
            request=request,
            headers=dict(exc.headers) if exc.headers else None,
        )
        _clear_refresh_cookie(error)
        return error

    return _deliver(response, tokens)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    response: Response,
    db: DbSession,
    refresh_cookie: RefreshCookie = None,
    body: RefreshRequest | None = None,
) -> None:
    token = _read_refresh_token(refresh_cookie, body)
    if token:
        auth_service.logout(db, token)
    if settings.REFRESH_COOKIE_ENABLED:
        _clear_refresh_cookie(response)


@router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
def logout_all(response: Response, db: DbSession, current_user: CurrentUser) -> None:
    """End every session of the current user (all devices)."""
    auth_service.logout_all(db, current_user.id)
    if settings.REFRESH_COOKIE_ENABLED:
        _clear_refresh_cookie(response)


@router.get("/me", response_model=UserRead)
def me(current_user: CurrentUser):
    return current_user
