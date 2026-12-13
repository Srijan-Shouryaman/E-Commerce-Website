from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # App
    PROJECT_NAME: str = "E-Commerce Store API"
    VERSION: str = "0.2.0"
    API_V1_PREFIX: str = "/api/v1"

    DATABASE_URL: str
    TEST_DATABASE_URL: str | None = None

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

    # Rate limiting
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_BACKEND: Literal["memory", "postgres"] = "memory"

    # Storage adapter
    STORAGE_BACKEND: Literal["local", "s3"] = "local"
    STORAGE_LOCAL_DIR: str = "./uploads"
    STORAGE_BASE_URL: str = "/uploads"
    S3_BUCKET: str = ""
    S3_REGION: str = ""
    S3_ENDPOINT_URL: str = ""

    # Notification adapters
    EMAIL_BACKEND: Literal["console", "smtp"] = "console"
    SMS_BACKEND: Literal["console", "webhook"] = "console"
    SMTP_HOST: str = "localhost"
    SMTP_PORT: int = 1025
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM: str = "noreply@store.local"
    SMS_WEBHOOK_URL: str = ""


settings = Settings()
