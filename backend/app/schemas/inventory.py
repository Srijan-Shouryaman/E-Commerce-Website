from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SerialType = Literal["serial", "imei"]
SerialStatus = Literal[
    "in_stock", "allocated", "shipped", "delivered", "returned", "defective", "scrapped"
]
ManualAdjustmentReason = Literal["restock", "damage", "audit"]


class InventoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variant_id: int
    vendor_id: int
    on_hand: int
    reserved: int
    available: int
    low_stock_threshold: int
    is_low_stock: bool
    updated_at: datetime


class InventoryAdjustRequest(BaseModel):
    delta: int = Field(description="Positive to add stock, negative to remove stock")
    reason: ManualAdjustmentReason = "restock"
    low_stock_threshold: int | None = Field(default=None, ge=0)
    note: str | None = Field(default=None, max_length=500)


class InventoryThresholdUpdate(BaseModel):
    low_stock_threshold: int = Field(ge=0)


class InventoryAdjustmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variant_id: int
    delta: int
    reason: str
    reference_type: str | None
    reference_id: str | None
    actor_user_id: int | None
    note: str | None
    created_at: datetime


class SerialCreateItem(BaseModel):
    serial_value: str = Field(min_length=3, max_length=120)
    serial_type: SerialType = "serial"
    notes: str | None = Field(default=None, max_length=500)


class SerialBulkCreateRequest(BaseModel):
    items: list[SerialCreateItem] = Field(min_length=1, max_length=500)
    sync_stock: bool = Field(
        default=True,
        description="If true, also increment variant on_hand stock by the number of registered serials",
    )


class SerialStatusUpdate(BaseModel):
    status: Literal["in_stock", "defective", "scrapped"]
    notes: str | None = Field(default=None, max_length=500)


class SerialRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variant_id: int
    serial_value: str
    serial_type: str
    status: str
    notes: str | None
    created_at: datetime
    updated_at: datetime


class ReservationLineRequest(BaseModel):
    variant_id: int
    quantity: int = Field(gt=0)


class ReservationCreateRequest(BaseModel):
    hold_token: str | None = Field(default=None, min_length=4, max_length=100)
    items: list[ReservationLineRequest] = Field(min_length=1)
    ttl_minutes: int | None = Field(default=None, ge=1, le=120)


class ReservationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    variant_id: int
    user_id: int | None
    hold_token: str
    quantity: int
    status: str
    expires_at: datetime
    created_at: datetime
