from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

ShipmentStatus = Literal[
    "packed",
    "shipped",
    "in_transit",
    "out_for_delivery",
    "delivered",
    "refused",
    "returned_to_sender",
]
ReturnType = Literal["refund", "replacement"]
ItemCondition = Literal["unopened", "opened", "defective"]
RestockDecision = Literal["restock", "mark_defective", "scrap"]


class ShipmentCreateRequest(BaseModel):
    carrier_code: str | None = Field(default=None, max_length=50)
    tracking_number: str | None = Field(default=None, max_length=120)
    note: str | None = Field(default=None, max_length=500)


class ShipmentStatusUpdateRequest(BaseModel):
    status: ShipmentStatus
    location: str | None = Field(default=None, max_length=150)
    note: str | None = Field(default=None, max_length=500)
    refusal_reason: str | None = Field(default=None, max_length=255)


class ShipmentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    order_id: int
    carrier_code: str
    tracking_number: str
    status: str
    shipped_at: datetime | None
    delivered_at: datetime | None
    refused_at: datetime | None
    refusal_reason: str | None
    events_json: list[Any]
    created_at: datetime
    updated_at: datetime


class ReturnItemRequest(BaseModel):
    order_item_id: int
    quantity: int = Field(default=1, ge=1)
    serial_value: str | None = Field(default=None, max_length=120)
    reported_condition: ItemCondition


class ReturnCreateRequest(BaseModel):
    order_id: int
    return_type: ReturnType = "refund"
    reason: str = Field(min_length=3, max_length=1000)
    items: list[ReturnItemRequest] = Field(min_length=1)


class ReturnDecisionRequest(BaseModel):
    approve: bool
    admin_notes: str | None = Field(default=None, max_length=1000)


class ReturnItemInspection(BaseModel):
    return_item_id: int
    inspected_condition: ItemCondition
    restock_decision: RestockDecision | None = None


class ReturnInspectRequest(BaseModel):
    items: list[ReturnItemInspection] = Field(min_length=1)
    admin_notes: str | None = Field(default=None, max_length=1000)


class ReturnCompleteRequest(BaseModel):
    issue_refund: bool = True
    refund_reference: str | None = Field(default=None, max_length=120)
    admin_notes: str | None = Field(default=None, max_length=1000)


class ReturnItemRead(BaseModel):
    id: int
    order_item_id: int
    serial_number_id: int | None
    serial_value: str | None
    quantity: int
    reported_condition: str
    inspected_condition: str | None
    restock_decision: str | None


class ReturnRead(BaseModel):
    id: int
    return_number: str
    order_id: int
    user_id: int
    return_type: str
    status: str
    reason: str
    refund_amount_minor: int
    replacement_order_id: int | None
    admin_notes: str | None
    created_at: datetime
    updated_at: datetime
    items: list[ReturnItemRead]
