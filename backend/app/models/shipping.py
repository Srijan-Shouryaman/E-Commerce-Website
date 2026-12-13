from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ShippingZone(Base):
    """Serviceable delivery zone defining country/region/postal rules and COD eligibility."""

    __tablename__ = "shipping_zones"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(120), unique=True)
    country_codes: Mapped[list[Any]] = mapped_column(JSONB, default=lambda: ["IN"])
    region_codes: Mapped[list[Any] | None] = mapped_column(JSONB)
    postal_patterns: Mapped[list[Any] | None] = mapped_column(JSONB)
    cod_supported: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    priority: Mapped[int] = mapped_column(Integer, default=0)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    rates: Mapped[list[ShippingRate]] = relationship(
        back_populates="zone",
        cascade="all, delete-orphan",
        order_by="ShippingRate.base_price_minor",
    )


class ShippingRate(Base):
    __tablename__ = "shipping_rates"
    __table_args__ = (
        CheckConstraint(
            "rate_type IN ('flat', 'weight_based', 'order_total_based')",
            name="ck_shipping_rate_type",
        ),
        CheckConstraint("base_price_minor >= 0", name="ck_shipping_base_price"),
        CheckConstraint("per_kg_minor >= 0", name="ck_shipping_per_kg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    zone_id: Mapped[int] = mapped_column(
        ForeignKey("shipping_zones.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    carrier_code: Mapped[str] = mapped_column(String(50), default="standard")
    rate_type: Mapped[str] = mapped_column(String(30), default="flat")
    base_price_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    per_kg_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    free_above_minor: Mapped[int | None] = mapped_column(BigInteger)
    min_days: Mapped[int] = mapped_column(Integer, default=2)
    max_days: Mapped[int] = mapped_column(Integer, default=5)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    zone: Mapped[ShippingZone] = relationship(back_populates="rates")
