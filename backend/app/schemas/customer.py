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


class CustomerProfileUpdate(BaseModel):
    phone: str | None = Field(default=None, max_length=30)
    marketing_opt_in: bool | None = None


class CustomerCodBlockUpdate(BaseModel):
    cod_blocked: bool
    reason: str | None = Field(default=None, max_length=255)


class AddressCreate(BaseModel):
    label: str | None = Field(default=None, max_length=60)
    recipient_name: str = Field(min_length=1, max_length=150)
    phone: str = Field(min_length=5, max_length=30)
    line1: str = Field(min_length=1, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str = Field(min_length=1, max_length=120)
    state: str = Field(min_length=1, max_length=120)
    postal_code: str = Field(min_length=3, max_length=30)
    country_code: str = Field(default="IN", min_length=2, max_length=2)
    is_default_shipping: bool = False
    is_default_billing: bool = False


class AddressUpdate(BaseModel):
    label: str | None = Field(default=None, max_length=60)
    recipient_name: str | None = Field(default=None, min_length=1, max_length=150)
    phone: str | None = Field(default=None, min_length=5, max_length=30)
    line1: str | None = Field(default=None, min_length=1, max_length=255)
    line2: str | None = Field(default=None, max_length=255)
    city: str | None = Field(default=None, min_length=1, max_length=120)
    state: str | None = Field(default=None, min_length=1, max_length=120)
    postal_code: str | None = Field(default=None, min_length=3, max_length=30)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    is_default_shipping: bool | None = None
    is_default_billing: bool | None = None


class AddressRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    label: str | None
    recipient_name: str
    phone: str
    line1: str
    line2: str | None
    city: str
    state: str
    postal_code: str
    country_code: str
    is_default_shipping: bool
    is_default_billing: bool
    created_at: datetime
    updated_at: datetime
