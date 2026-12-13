from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CheckoutRequest(BaseModel):
    shipping_address_id: int
    billing_address_id: int | None = None
    shipping_rate_id: int
    payment_provider: str = Field(default="cod", max_length=40)
    coupon_code: str | None = Field(default=None, max_length=50)
    hold_token: str | None = Field(default=None, max_length=100)
    notes: str | None = Field(default=None, max_length=1000)


class OrderCancelRequest(BaseModel):
    reason: str = Field(min_length=2, max_length=255)


class OrderStatusUpdateRequest(BaseModel):
    status: Literal[
        "confirmed",
        "processing",
        "packed",
        "shipped",
        "out_for_delivery",
        "delivered",
        "refused",
        "cancelled",
        "returned",
    ]
    note: str | None = Field(default=None, max_length=500)


class AssignSerialsRequest(BaseModel):
    serial_values: list[str] = Field(min_length=1, max_length=100)


class CollectCodRequest(BaseModel):
    amount_minor: int | None = Field(default=None, gt=0)
    reference: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


class ManualRefundRequest(BaseModel):
    amount_minor: int = Field(gt=0)
    reason: str = Field(min_length=2, max_length=500)
    reference: str | None = Field(default=None, max_length=120)
    return_id: int | None = None


class OrderItemSerialRead(BaseModel):
    id: int
    serial_number_id: int
    serial_value: str
    serial_type: str
    assigned_at: datetime
    released_at: datetime | None


class OrderItemRead(BaseModel):
    id: int
    vendor_id: int
    product_id: int
    variant_id: int
    parent_order_item_id: int | None
    product_type: str
    service_kind: str | None
    sku_snapshot: str
    title_snapshot: str
    quantity: int
    unit_price_minor: int
    discount_minor: int
    tax_rate_bps: int
    tax_minor: int
    line_total_minor: int
    requires_serial: bool
    warranty_months_snapshot: int
    extra_warranty_months_snapshot: int
    return_window_days_snapshot: int
    digital_released_at: datetime | None
    serials: list[OrderItemSerialRead] = []


class PaymentTransactionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    payment_id: int
    order_id: int
    return_id: int | None
    tx_type: str
    amount_minor: int
    status: str
    reference: str | None
    reason: str | None
    actor_user_id: int | None
    created_at: datetime


class PaymentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    provider: str
    provider_reference: str | None
    status: str
    amount_minor: int
    refunded_minor: int
    cod_fee_minor: int
    currency_code: str
    collected_by_user_id: int | None
    collected_at: datetime | None
    created_at: datetime
    transactions: list[PaymentTransactionRead] = []


class OrderStatusHistoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_status: str | None
    to_status: str
    actor_user_id: int | None
    note: str | None
    created_at: datetime


class OrderSummaryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_number: str
    user_id: int
    status: str
    payment_status: str
    payment_provider: str
    currency_code: str
    subtotal_minor: int
    discount_minor: int
    tax_minor: int
    shipping_minor: int
    cod_fee_minor: int
    total_minor: int
    coupon_code: str | None
    created_at: datetime


class OrderDetailRead(OrderSummaryRead):
    tax_inclusive: bool
    shipping_address_snapshot: dict[str, Any]
    billing_address_snapshot: dict[str, Any]
    shipping_method_snapshot: dict[str, Any]
    notes: str | None
    cancelled_reason: str | None
    updated_at: datetime
    items: list[OrderItemRead]
    payments: list[PaymentRead]
    status_history: list[OrderStatusHistoryRead]


class InvoiceRead(BaseModel):
    invoice_number: str
    order_id: int
    order_number: str
    issued_at: datetime
    data: dict[str, Any]


class DigitalGoodsItemRead(BaseModel):
    order_item_id: int
    sku: str
    title: str
    released_at: datetime
    delivery_meta: dict[str, Any] | None
