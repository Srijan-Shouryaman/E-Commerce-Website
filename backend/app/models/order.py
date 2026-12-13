from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.inventory import SerialNumber
    from app.models.payment import Payment


class Order(Base):
    __tablename__ = "orders"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'confirmed', 'processing', 'packed', 'shipped', "
            "'out_for_delivery', 'delivered', 'refused', 'cancelled', 'returned')",
            name="ck_orders_status",
        ),
        CheckConstraint(
            "payment_status IN ('unpaid', 'pending_cod', 'paid', 'partially_refunded', 'refunded', 'failed', 'voided')",
            name="ck_orders_payment_status",
        ),
        CheckConstraint("total_minor >= 0", name="ck_orders_total_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_number: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )

    # Order lifecycle status tracked independently from payment_status
    status: Mapped[str] = mapped_column(String(30), default="confirmed", index=True)
    payment_status: Mapped[str] = mapped_column(String(30), default="pending_cod", index=True)
    payment_provider: Mapped[str] = mapped_column(String(40), default="cod")

    currency_code: Mapped[str] = mapped_column(String(3), default="INR")
    tax_inclusive: Mapped[bool] = mapped_column(Boolean, default=True)
    subtotal_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    discount_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    shipping_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    cod_fee_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    total_minor: Mapped[int] = mapped_column(BigInteger, default=0)

    coupon_code: Mapped[str | None] = mapped_column(String(50))
    shipping_address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    billing_address_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    shipping_method_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB)
    notes: Mapped[str | None] = mapped_column(Text)
    cancelled_reason: Mapped[str | None] = mapped_column(String(255))

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderItem.id",
    )
    status_history: Mapped[list[OrderStatusHistory]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
        order_by="OrderStatusHistory.id",
    )
    payments: Mapped[list[Payment]] = relationship(
        back_populates="order",
        order_by="Payment.id",
    )
    invoice: Mapped[Invoice | None] = relationship(
        back_populates="order", uselist=False
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="ck_order_items_qty_pos"),
        CheckConstraint("unit_price_minor >= 0", name="ck_order_items_unit_price"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    vendor_id: Mapped[int] = mapped_column(
        ForeignKey("vendors.id", ondelete="RESTRICT"), index=True
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"), index=True
    )
    variant_id: Mapped[int] = mapped_column(
        ForeignKey("product_variants.id", ondelete="RESTRICT"), index=True
    )
    parent_order_item_id: Mapped[int | None] = mapped_column(
        ForeignKey("order_items.id", ondelete="SET NULL"), index=True
    )

    product_type: Mapped[str] = mapped_column(String(20))
    service_kind: Mapped[str | None] = mapped_column(String(50))
    sku_snapshot: Mapped[str] = mapped_column(String(100))
    title_snapshot: Mapped[str] = mapped_column(String(300))

    quantity: Mapped[int] = mapped_column(Integer)
    unit_price_minor: Mapped[int] = mapped_column(BigInteger)
    discount_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    tax_rate_bps: Mapped[int] = mapped_column(Integer, default=0)
    tax_minor: Mapped[int] = mapped_column(BigInteger, default=0)
    line_total_minor: Mapped[int] = mapped_column(BigInteger)

    requires_serial: Mapped[bool] = mapped_column(Boolean, default=False)
    warranty_months_snapshot: Mapped[int] = mapped_column(Integer, default=0)
    extra_warranty_months_snapshot: Mapped[int] = mapped_column(Integer, default=0)
    return_window_days_snapshot: Mapped[int] = mapped_column(Integer, default=0)
    digital_delivery_meta_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    digital_released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order: Mapped[Order] = relationship(back_populates="items")
    serial_assignments: Mapped[list[OrderItemSerial]] = relationship(
        back_populates="order_item",
        cascade="all, delete-orphan",
        order_by="OrderItemSerial.id",
    )


class OrderItemSerial(Base):
    """Links an assigned serial/IMEI to an order item during packing.

    Protected by a PostgreSQL partial unique index on (serial_number_id) WHERE released_at IS NULL
    so one serial/IMEI can never be assigned to two active orders simultaneously.
    """

    __tablename__ = "order_item_serials"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), index=True
    )
    serial_number_id: Mapped[int] = mapped_column(
        ForeignKey("serial_numbers.id", ondelete="RESTRICT"), index=True
    )
    assigned_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    assigned_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    released_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    order_item: Mapped[OrderItem] = relationship(back_populates="serial_assignments")
    serial_number: Mapped[SerialNumber] = relationship()


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    from_status: Mapped[str | None] = mapped_column(String(30))
    to_status: Mapped[str] = mapped_column(String(30))
    actor_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    order: Mapped[Order] = relationship(back_populates="status_history")


class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[int] = mapped_column(primary_key=True)
    invoice_number: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), unique=True, index=True
    )
    issued_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    snapshot_json: Mapped[dict[str, Any]] = mapped_column(JSONB)

    order: Mapped[Order] = relationship(back_populates="invoice")
