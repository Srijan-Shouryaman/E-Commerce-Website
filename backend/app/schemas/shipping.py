from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

RateType = Literal["flat", "weight_based", "order_total_based"]


class ShippingRateCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    carrier_code: str = Field(default="standard", max_length=50)
    rate_type: RateType = "flat"
    base_price_minor: int = Field(default=0, ge=0)
    per_kg_minor: int = Field(default=0, ge=0)
    free_above_minor: int | None = Field(default=None, ge=0)
    min_days: int = Field(default=2, ge=0, le=60)
    max_days: int = Field(default=5, ge=0, le=90)
    is_active: bool = True


class ShippingRateRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    zone_id: int
    name: str
    carrier_code: str
    rate_type: str
    base_price_minor: int
    per_kg_minor: int
    free_above_minor: int | None
    min_days: int
    max_days: int
    is_active: bool


class ShippingZoneCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    country_codes: list[str] = Field(default_factory=lambda: ["IN"], min_length=1)
    region_codes: list[str] | None = None
    postal_patterns: list[str] | None = None
    cod_supported: bool = True
    is_active: bool = True
    priority: int = 0
    rates: list[ShippingRateCreate] = Field(default_factory=list)


class ShippingZoneUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    country_codes: list[str] | None = None
    region_codes: list[str] | None = None
    postal_patterns: list[str] | None = None
    cod_supported: bool | None = None
    is_active: bool | None = None
    priority: int | None = None


class ShippingZoneRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    country_codes: list[str]
    region_codes: list[str] | None
    postal_patterns: list[str] | None
    cod_supported: bool
    is_active: bool
    priority: int
    rates: list[ShippingRateRead] = []


class ShippingOptionRead(BaseModel):
    rate_id: int
    zone_id: int
    zone_name: str
    carrier_code: str
    name: str
    price_minor: int
    min_days: int
    max_days: int
    cod_supported: bool
