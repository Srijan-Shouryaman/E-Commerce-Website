from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.product import Product


class Category(Base):
    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(primary_key=True)
    parent_id: Mapped[int | None] = mapped_column(
        ForeignKey("categories.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(120))
    slug: Mapped[str] = mapped_column(String(120), unique=True, index=True)
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    compare_enabled: Mapped[bool] = mapped_column(Boolean, default=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    parent: Mapped[Category | None] = relationship(remote_side=[id])
    category_attributes: Mapped[list[CategoryAttribute]] = relationship(
        back_populates="category",
        cascade="all, delete-orphan",
        order_by="CategoryAttribute.sort_order",
    )
    products: Mapped[list[Product]] = relationship(back_populates="category")


class AttributeDefinition(Base):
    """Generic typed specification/attribute definition (reusable across store domains)."""

    __tablename__ = "attribute_definitions"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    # One of: string, integer, decimal, boolean, enum
    data_type: Mapped[str] = mapped_column(String(20))
    unit: Mapped[str | None] = mapped_column(String(30))
    allowed_values: Mapped[list[Any] | None] = mapped_column(JSONB)
    is_filterable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_comparable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_variant_axis: Mapped[bool] = mapped_column(Boolean, default=False)


class CategoryAttribute(Base):
    """Binds typed attributes to a category (e.g., Phones -> RAM, Storage, Screen Size)."""

    __tablename__ = "category_attributes"

    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="CASCADE"), primary_key=True
    )
    attribute_id: Mapped[int] = mapped_column(
        ForeignKey("attribute_definitions.id", ondelete="CASCADE"), primary_key=True
    )
    is_required: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    category: Mapped[Category] = relationship(back_populates="category_attributes")
    attribute: Mapped[AttributeDefinition] = relationship()
