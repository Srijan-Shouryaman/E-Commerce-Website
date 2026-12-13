from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class CustomerProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    user_id: int
    phone: str | None
    marketing_opt_in: bool
    cod_blocked: bool
    cod_blocked_reason: str | None
    cod_blocked_at: datetime | None
    cod_blocked_by_user_id: int | None
    created_at: datetime
    updated_at: datetime


class CustomerCodBlockUpdate(BaseModel):
    cod_blocked: bool
    reason: str | None = Field(default=None, max_length=255)
