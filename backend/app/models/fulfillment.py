from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.inventory import SerialNumber
    from app.models.order import Order, OrderItem


class Shipment(Base):
    __tablename__ = "shipments"
    __table_args__ = (
        CheckConstraint(
            "status IN ('packed', 'shipped', 'in_transit', 'out_for_delivery', 'delivered', 'refused', 'returned_to_sender')",
            name="ck_shipments_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    carrier_code: Mapped[str] = mapped_column(String(50), default="standard")
    tracking_number: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    status: Mapped[str] = mapped_column(String(30), default="shipped", index=True)

    shipped_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refused_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    refusal_reason: Mapped[str | None] = mapped_column(String(255))
    events_json: Mapped[list[Any]] = mapped_column(JSONB, default=list)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    order: Mapped[Order] = relationship()


class ReturnRequest(Base):
    __tablename__ = "returns"
    __table_args__ = (
        CheckConstraint(
            "return_type IN ('refund', 'replacement')", name="ck_returns_type"
        ),
        CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'received', 'inspected', 'completed')",
            name="ck_returns_status",
        ),
        CheckConstraint("refund_amount_minor >= 0", name="ck_returns_refund_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    return_number: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    return_type: Mapped[str] = mapped_column(String(20), default="refund")
    status: Mapped[str] = mapped_column(String(20), default="requested", index=True)
    reason: Mapped[str] = mapped_column(Text)
    refund_amount_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    replacement_order_id: Mapped[int | None] = mapped_column(
        ForeignKey("orders.id", ondelete="SET NULL"), index=True
    )
    admin_notes: Mapped[str | None] = mapped_column(Text)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list[ReturnItem]] = relationship(
        back_populates="return_request",
        cascade="all, delete-orphan",
        order_by="ReturnItem.id",
    )


class ReturnItem(Base):
    __tablename__ = "return_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_return_items_qty_pos"),
        CheckConstraint(
            "reported_condition IN ('unopened', 'opened', 'defective')",
            name="ck_return_items_reported_cond",
        ),
        CheckConstraint(
            "inspected_condition IS NULL OR inspected_condition IN ('unopened', 'opened', 'defective')",
            name="ck_return_items_inspected_cond",
        ),
        CheckConstraint(
            "restock_decision IS NULL OR restock_decision IN ('restock', 'mark_defective', 'scrap')",
            name="ck_return_items_restock_decision",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    return_id: Mapped[int] = mapped_column(
        ForeignKey("returns.id", ondelete="CASCADE"), index=True
    )
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("order_items.id", ondelete="RESTRICT"), index=True
    )
    serial_number_id: Mapped[int | None] = mapped_column(
        ForeignKey("serial_numbers.id", ondelete="RESTRICT"), index=True
    )
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    reported_condition: Mapped[str] = mapped_column(String(20))
    inspected_condition: Mapped[str | None] = mapped_column(String(20))
    restock_decision: Mapped[str | None] = mapped_column(String(20))

    return_request: Mapped[ReturnRequest] = relationship(back_populates="items")
    order_item: Mapped[OrderItem] = relationship()
    serial_number: Mapped[SerialNumber | None] = relationship()
