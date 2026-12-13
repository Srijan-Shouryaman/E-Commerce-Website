from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ReviewStatus = Literal["published", "hidden", "flagged"]


class ReviewCreate(BaseModel):
    rating: int = Field(ge=1, le=5)
    title: str | None = Field(default=None, max_length=200)
    body: str | None = Field(default=None, max_length=3000)


class ReviewModerateRequest(BaseModel):
    status: ReviewStatus


class ReviewRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    user_id: int
    order_item_id: int | None
    rating: int
    title: str | None
    body: str | None
    is_verified_purchase: bool
    status: str
    created_at: datetime
    updated_at: datetime


class ProductReviewsSummaryRead(BaseModel):
    product_id: int
    average_rating: float | None
    review_count: int
    items: list[ReviewRead]
    total: int
    page: int
    page_size: int
    pages: int
