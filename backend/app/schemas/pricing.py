from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

DiscountType = Literal["percent_bps", "fixed_minor", "free_shipping"]


class TaxRuleCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    tax_class_code: str = Field(default="standard", max_length=50)
    country_code: str = Field(default="IN", min_length=2, max_length=2)
    region_code: str | None = Field(default=None, max_length=20)
    postal_pattern: str | None = Field(default=None, max_length=50)
    rate_bps: int = Field(ge=0, le=10000)
    priority: int = 0
    is_active: bool = True


class TaxRuleUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    tax_class_code: str | None = Field(default=None, max_length=50)
    country_code: str | None = Field(default=None, min_length=2, max_length=2)
    region_code: str | None = Field(default=None, max_length=20)
    postal_pattern: str | None = Field(default=None, max_length=50)
    rate_bps: int | None = Field(default=None, ge=0, le=10000)
    priority: int | None = None
    is_active: bool | None = None


class TaxRuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    tax_class_code: str
    country_code: str
    region_code: str | None
    postal_pattern: str | None
    rate_bps: int
    priority: int
    is_active: bool


class CouponCreate(BaseModel):
    code: str = Field(min_length=2, max_length=50)
    description: str | None = Field(default=None, max_length=255)
    discount_type: DiscountType
    value: int = Field(default=0, ge=0)
    min_order_minor: int = Field(default=0, ge=0)
    max_discount_minor: int | None = Field(default=None, ge=0)
    usage_limit: int | None = Field(default=None, ge=1)
    per_user_limit: int | None = Field(default=None, ge=1)
    applicable_category_ids: list[int] | None = None
    applicable_product_ids: list[int] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool = True


class CouponUpdate(BaseModel):
    description: str | None = Field(default=None, max_length=255)
    value: int | None = Field(default=None, ge=0)
    min_order_minor: int | None = Field(default=None, ge=0)
    max_discount_minor: int | None = Field(default=None, ge=0)
    usage_limit: int | None = Field(default=None, ge=1)
    per_user_limit: int | None = Field(default=None, ge=1)
    applicable_category_ids: list[int] | None = None
    applicable_product_ids: list[int] | None = None
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    is_active: bool | None = None


class CouponRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    description: str | None
    discount_type: str
    value: int
    min_order_minor: int
    max_discount_minor: int | None
    usage_limit: int | None
    per_user_limit: int | None
    used_count: int
    applicable_category_ids: list[int] | None
    applicable_product_ids: list[int] | None
    starts_at: datetime | None
    ends_at: datetime | None
    is_active: bool


class PricedLineRead(BaseModel):
    variant_id: int
    product_id: int
    sku: str
    title: str
    product_type: str
    quantity: int
    unit_price_minor: int
    line_subtotal_minor: int
    discount_minor: int
    tax_rate_bps: int
    tax_minor: int
    line_total_minor: int


class PricingQuoteRead(BaseModel):
    currency_code: str
    tax_inclusive: bool
    coupon_code: str | None
    free_shipping: bool
    subtotal_minor: int
    discount_minor: int
    tax_minor: int
    shipping_minor: int
    cod_fee_minor: int
    total_minor: int
    lines: list[PricedLineRead]
