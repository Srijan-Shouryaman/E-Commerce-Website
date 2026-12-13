from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.inventory import SerialNumber
    from app.models.order import Order, OrderItem


class Warranty(Base):
    __tablename__ = "warranties"
    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'expired', 'voided')", name="ck_warranties_status"
        ),
        CheckConstraint("base_months >= 0", name="ck_warranties_base_nonneg"),
        CheckConstraint("extended_months >= 0", name="ck_warranties_ext_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    warranty_number: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id", ondelete="CASCADE"), index=True
    )
    order_item_id: Mapped[int] = mapped_column(
        ForeignKey("order_items.id", ondelete="CASCADE"), index=True
    )
    serial_number_id: Mapped[int | None] = mapped_column(
        ForeignKey("serial_numbers.id", ondelete="RESTRICT"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )

    base_months: Mapped[int] = mapped_column(Integer, default=0)
    extended_months: Mapped[int] = mapped_column(Integer, default=0)
    starts_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ends_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(20), default="active", index=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    order: Mapped[Order] = relationship()
    order_item: Mapped[OrderItem] = relationship()
    serial_number: Mapped[SerialNumber | None] = relationship()
    claims: Mapped[list[WarrantyClaim]] = relationship(
        back_populates="warranty",
        cascade="all, delete-orphan",
        order_by="WarrantyClaim.id.desc()",
    )


class WarrantyClaim(Base):
    __tablename__ = "warranty_claims"
    __table_args__ = (
        CheckConstraint(
            "status IN ('submitted', 'under_review', 'approved', 'in_repair', 'replaced', 'rejected', 'closed')",
            name="ck_warranty_claims_status",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    claim_number: Mapped[str] = mapped_column(String(60), unique=True, index=True)
    warranty_id: Mapped[int] = mapped_column(
        ForeignKey("warranties.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    issue_description: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="submitted", index=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text)
    replacement_serial_id: Mapped[int | None] = mapped_column(
        ForeignKey("serial_numbers.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    warranty: Mapped[Warranty] = relationship(back_populates="claims")
    replacement_serial: Mapped[SerialNumber | None] = relationship()
