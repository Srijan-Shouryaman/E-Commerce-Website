from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class PublicStoreSettingsRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    store_name: str
    currency_code: str
    currency_minor_unit: int
    tax_inclusive: bool
    cod_enabled: bool
    cod_min_order_minor: int
    cod_max_order_minor: int
    cod_fee_minor: int
    feature_flags: dict[str, Any]


class StoreSettingsRead(PublicStoreSettingsRead):
    id: int
    store_key: str
    default_tax_rate_bps: int
    cod_max_open_unpaid_orders: int
    release_digital_before_payment: bool
    reservation_ttl_minutes: int
    low_stock_default_threshold: int
    updated_at: datetime


class StoreSettingsUpdate(BaseModel):
    store_name: str | None = Field(default=None, min_length=1, max_length=150)
    currency_code: str | None = Field(default=None, min_length=3, max_length=3)
    currency_minor_unit: int | None = Field(default=None, ge=0, le=4)
    tax_inclusive: bool | None = None
    default_tax_rate_bps: int | None = Field(default=None, ge=0, le=10000)
    cod_enabled: bool | None = None
    cod_min_order_minor: int | None = Field(default=None, ge=0)
    cod_max_order_minor: int | None = Field(default=None, ge=0)
    cod_fee_minor: int | None = Field(default=None, ge=0)
    cod_max_open_unpaid_orders: int | None = Field(default=None, ge=0, le=100)
    release_digital_before_payment: bool | None = None
    reservation_ttl_minutes: int | None = Field(default=None, ge=1, le=1440)
    low_stock_default_threshold: int | None = Field(default=None, ge=0, le=100000)
    feature_flags: dict[str, bool] | None = None
