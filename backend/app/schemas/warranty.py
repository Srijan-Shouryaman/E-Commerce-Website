from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClaimStatus = Literal[
    "submitted",
    "under_review",
    "approved",
    "in_repair",
    "replaced",
    "rejected",
    "closed",
]


class WarrantyRead(BaseModel):
    id: int
    warranty_number: str
    order_id: int
    order_number: str
    order_item_id: int
    sku: str
    title: str
    serial_value: str | None
    base_months: int
    extended_months: int
    total_months: int
    starts_at: datetime
    ends_at: datetime
    status: str
    is_currently_valid: bool
    days_remaining: int


class WarrantyClaimCreate(BaseModel):
    warranty_id: int
    issue_description: str = Field(min_length=5, max_length=2000)


class WarrantyClaimUpdate(BaseModel):
    status: ClaimStatus
    resolution_notes: str | None = Field(default=None, max_length=2000)
    replacement_serial_value: str | None = Field(default=None, max_length=120)


class WarrantyClaimRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    claim_number: str
    warranty_id: int
    user_id: int
    issue_description: str
    status: str
    resolution_notes: str | None
    replacement_serial_id: int | None
    created_at: datetime
    updated_at: datetime
