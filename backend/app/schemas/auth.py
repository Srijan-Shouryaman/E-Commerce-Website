from pydantic import BaseModel, EmailStr, Field


class TokenPair(BaseModel):
    access_token: str
    # None (and omitted from the response) when the refresh token travels in a cookie
    refresh_token: str | None = None
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str | None = Field(default=None, max_length=255)
    phone: str | None = Field(default=None, max_length=30)
