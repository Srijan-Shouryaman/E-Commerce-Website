from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    PROJECT_NAME: str = "FastAPI Backend"
    VERSION: str = "0.1.0"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str

    SECRET_KEY: str = Field(min_length=32)
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    # Seconds during which the previous refresh token is still accepted after a rotation
    # (covers lost responses and concurrent tabs). 0 disables the grace window.
    REFRESH_GRACE_SECONDS: int = Field(default=10, ge=0)

    # Refresh token delivery.
    # False: refresh token is returned in the JSON body (mobile / non-browser clients).
    # True:  refresh token is sent as an HttpOnly cookie and never appears in the body (browsers).
    REFRESH_COOKIE_ENABLED: bool = True
    REFRESH_COOKIE_NAME: str = "refresh_token"
    COOKIE_SECURE: bool = True  # set False only for plain-http local dev
    COOKIE_SAMESITE: Literal["lax", "strict", "none"] = "strict"


settings = Settings()
