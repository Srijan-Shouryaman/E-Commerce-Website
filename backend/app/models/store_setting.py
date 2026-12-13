from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import BigInteger, Boolean, DateTime, Integer, String, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

DEFAULT_FEATURE_FLAGS: dict[str, bool] = {
    "reviews_enabled": True,
    "wishlist_enabled": True,
    "comparison_enabled": True,
    "guest_cart_enabled": True,
    "multi_vendor_enabled": False,
}


class StoreSetting(Base):
    """Singleton store configuration controlling currency, tax, COD, and feature toggles."""

    __tablename__ = "store_settings"

    id: Mapped[int] = mapped_column(primary_key=True)
    store_key: Mapped[str] = mapped_column(String(50), unique=True, default="default")
    store_name: Mapped[str] = mapped_column(String(150), default="ElectroStore")

    # Currency (ISO 4217; all monetary values stored as integer minor units)
    currency_code: Mapped[str] = mapped_column(String(3), default="INR")
    currency_minor_unit: Mapped[int] = mapped_column(Integer, default=2)

    # Tax defaults (basis points: 1800 = 18.00%)
    tax_inclusive: Mapped[bool] = mapped_column(Boolean, default=True)
    default_tax_rate_bps: Mapped[int] = mapped_column(Integer, default=1800)

    # Cash on Delivery (COD) rules
    cod_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    cod_min_order_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    cod_max_order_minor: Mapped[int] = mapped_column(BigInteger, default=5000000)  # ₹50,000.00
    cod_fee_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    cod_max_open_unpaid_orders: Mapped[int] = mapped_column(Integer, default=2)

    # Fulfillment & inventory defaults
    release_digital_before_payment: Mapped[bool] = mapped_column(Boolean, default=False)
    reservation_ttl_minutes: Mapped[int] = mapped_column(Integer, default=15)
    low_stock_default_threshold: Mapped[int] = mapped_column(Integer, default=5)

    feature_flags: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=lambda: dict(DEFAULT_FEATURE_FLAGS)
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )
