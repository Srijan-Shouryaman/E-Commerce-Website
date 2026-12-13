from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.product import ProductVariant
    from app.models.vendor import Vendor


class InventoryItem(Base):
    """Variant-level stock ledger protected with row-level locking."""

    __tablename__ = "inventory_items"
    __table_args__ = (
        CheckConstraint("on_hand >= 0", name="ck_inventory_on_hand_nonneg"),
        CheckConstraint("reserved >= 0", name="ck_inventory_reserved_nonneg"),
        CheckConstraint("reserved <= on_hand", name="ck_inventory_reserved_lte_on_hand"),
        CheckConstraint("low_stock_threshold >= 0", name="ck_inventory_threshold_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), unique=True, index=True
    )
    vendor_id: Mapped[int] = mapped_column(
        ForeignKey("vendors.id", ondelete="RESTRICT"), index=True
    )
    on_hand: Mapped[int] = mapped_column(Integer, default=0)
    reserved: Mapped[int] = mapped_column(Integer, default=0)
    low_stock_threshold: Mapped[int] = mapped_column(Integer, default=5)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    variant: Mapped[ProductVariant] = relationship()
    vendor: Mapped[Vendor] = relationship()

    @property
    def available(self) -> int:
        return self.on_hand - self.reserved


class SerialNumber(Base):
    """Tracks individual hardware serial numbers / IMEIs per product variant."""

    __tablename__ = "serial_numbers"
    __table_args__ = (
        CheckConstraint("serial_type IN ('serial', 'imei')", name="ck_serial_type"),
        CheckConstraint(
            "status IN ('in_stock', 'allocated', 'shipped', 'delivered', 'returned', 'defective', 'scrapped')",
            name="ck_serial_status",
        ),
        Index("ix_serial_variant_status", "variant_id", "status"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    serial_value: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    serial_type: Mapped[str] = mapped_column(String(20), default="serial")
    status: Mapped[str] = mapped_column(String(30), default="in_stock", index=True)
    notes: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    variant: Mapped[ProductVariant] = relationship()


class StockReservation(Base):
    """Pre-order / checkout stock hold with TTL.

    May expire during checkout, but once an order is placed it is marked `committed`
    and stock is permanently deducted from `on_hand` so COD orders never expire.
    """

    __tablename__ = "stock_reservations"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_reservation_qty_pos"),
        CheckConstraint(
            "status IN ('active', 'committed', 'released', 'expired')",
            name="ck_reservation_status",
        ),
        Index("ix_reservation_status_expires", "status", "expires_at"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    hold_token: Mapped[str] = mapped_column(String(100), index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )


class InventoryAdjustment(Base):
    """Immutable audit ledger of every stock movement."""

    __tablename__ = "inventory_adjustments"
    __table_args__ = (
        CheckConstraint(
            "reason IN ('restock', 'damage', 'audit', 'order_commit', 'return_restock', 'refused_delivery', 'cancellation')",
            name="ck_inventory_adjustment_reason",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    delta: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(30), index=True)
    reference_type: Mapped[str | None] = mapped_column(String(50))
    reference_id: Mapped[str | None] = mapped_column(String(100))
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
