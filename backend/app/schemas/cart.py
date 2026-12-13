from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.pricing import PricingQuoteRead


class CartItemAddRequest(BaseModel):
    variant_id: int
    quantity: int = Field(default=1, ge=1, le=100)
    parent_cart_item_id: int | None = None


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(ge=1, le=100)


class CartCouponRequest(BaseModel):
    code: str = Field(min_length=2, max_length=50)


class CartMergeRequest(BaseModel):
    guest_token: str = Field(min_length=4, max_length=100)


class CartItemRead(BaseModel):
    id: int
    variant_id: int
    product_id: int
    parent_cart_item_id: int | None
    sku: str
    product_name: str
    variant_title: str
    product_type: str
    service_kind: str | None
    quantity: int
    unit_price_minor: int
    line_subtotal_minor: int
    added_at: datetime


class CartRead(BaseModel):
    id: int
    user_id: int | None
    guest_token: str | None
    coupon_code: str | None
    currency_code: str
    items: list[CartItemRead]
    quote: PricingQuoteRead


class WishlistAddRequest(BaseModel):
    variant_id: int


class WishlistItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variant_id: int
    product_id: int
    sku: str
    product_name: str
    variant_title: str
    price_minor: int
    created_at: datetime
