from pydantic import BaseModel


class TokenPair(BaseModel):
    access_token: str
    # None (and omitted from the response) when the refresh token travels in a cookie
    refresh_token: str | None = None
    token_type: str = "bearer"


class RefreshRequest(BaseModel):
    refresh_token: str