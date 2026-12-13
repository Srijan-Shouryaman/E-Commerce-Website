from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.user import User


class CustomerProfile(Base):
    """Per-customer profile and risk controls (including admin COD blocking)."""

    __tablename__ = "customer_profiles"

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    phone: Mapped[str | None] = mapped_column(String(30))
    marketing_opt_in: Mapped[bool] = mapped_column(Boolean, default=False)

    # Admin risk control to block Cash on Delivery for abusive accounts
    cod_blocked: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    cod_blocked_reason: Mapped[str | None] = mapped_column(String(255))
    cod_blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cod_blocked_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    user: Mapped[User] = relationship(foreign_keys=[user_id])
