from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class TopSkuSalesRead(BaseModel):
    variant_id: int
    sku: str
    title: str
    units_sold: int
    revenue_minor: int


class SalesReportRead(BaseModel):
    currency_code: str
    total_orders: int
    gross_sales_minor: int
    total_discount_minor: int
    total_tax_minor: int
    total_shipping_minor: int
    total_cod_fee_minor: int
    total_refunded_minor: int
    net_revenue_minor: int
    cod_collected_minor: int
    cod_pending_minor: int
    refused_orders_count: int
    low_stock_variants_count: int
    orders_by_status: dict[str, int]
    orders_by_payment_status: dict[str, int]
    top_skus: list[TopSkuSalesRead]


class JobRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    job_type: str
    payload_json: dict[str, Any]
    status: str
    attempts: int
    max_attempts: int
    run_at: datetime
    completed_at: datetime | None
    last_error: str | None
    created_at: datetime
