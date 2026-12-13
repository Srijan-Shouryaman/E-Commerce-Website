from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.models.brand import Brand
    from app.models.category import AttributeDefinition, Category
    from app.models.vendor import Vendor


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (
        CheckConstraint(
            "product_type IN ('physical', 'digital', 'service')",
            name="ck_products_type",
        ),
        CheckConstraint("warranty_months >= 0", name="ck_products_warranty_months"),
        CheckConstraint("return_window_days >= 0", name="ck_products_return_window_days"),
        CheckConstraint(
            "extra_warranty_months >= 0", name="ck_products_extra_warranty_months"
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    vendor_id: Mapped[int] = mapped_column(
        ForeignKey("vendors.id", ondelete="RESTRICT"), index=True
    )
    category_id: Mapped[int] = mapped_column(
        ForeignKey("categories.id", ondelete="RESTRICT"), index=True
    )
    brand_id: Mapped[int | None] = mapped_column(
        ForeignKey("brands.id", ondelete="SET NULL"), index=True
    )

    # physical | digital | service
    product_type: Mapped[str] = mapped_column(String(20), default="physical", index=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    slug: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    short_description: Mapped[str | None] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)

    # Domain-configurable product policies
    requires_serial: Mapped[bool] = mapped_column(Boolean, default=False)
    warranty_months: Mapped[int] = mapped_column(Integer, default=0)
    return_window_days: Mapped[int] = mapped_column(Integer, default=0)

    # Generic metadata for service add-ons (e.g., extended_warranty, installation)
    service_kind: Mapped[str | None] = mapped_column(String(50))
    extra_warranty_months: Mapped[int] = mapped_column(Integer, default=0)

    # Tax class code (resolved against tax_rules in Pricing module)
    tax_class_code: Mapped[str] = mapped_column(String(50), default="standard", index=True)

    # Digital goods delivery metadata (download key, license pool, instructions)
    digital_delivery_meta: Mapped[dict[str, Any] | None] = mapped_column(JSONB)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    vendor: Mapped[Vendor] = relationship()
    category: Mapped[Category] = relationship(back_populates="products")
    brand: Mapped[Brand | None] = relationship()
    variants: Mapped[list[ProductVariant]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductVariant.id",
    )
    attribute_values: Mapped[list[ProductAttributeValue]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
    )
    media: Mapped[list[ProductMedia]] = relationship(
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductMedia.sort_order",
    )
    relations: Mapped[list[ProductRelation]] = relationship(
        foreign_keys="ProductRelation.product_id",
        back_populates="product",
        cascade="all, delete-orphan",
        order_by="ProductRelation.sort_order",
    )


class ProductVariant(Base):
    __tablename__ = "product_variants"
    __table_args__ = (
        CheckConstraint("price_minor >= 0", name="ck_variants_price_minor"),
        CheckConstraint("weight_grams >= 0", name="ck_variants_weight_grams"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    sku: Mapped[str] = mapped_column(String(100), unique=True, index=True)
    barcode: Mapped[str | None] = mapped_column(String(100), index=True)
    title: Mapped[str] = mapped_column(String(200))

    # Money stored strictly as integer minor units (e.g. paise)
    price_minor: Mapped[int] = mapped_column(BigInteger)
    compare_at_price_minor: Mapped[int | None] = mapped_column(BigInteger)
    cost_minor: Mapped[int | None] = mapped_column(BigInteger)

    weight_grams: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, index=True)
    option_values: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="variants")


class ProductAttributeValue(Base):
    """Typed attribute value attached to a product (or optionally overridden per variant)."""

    __tablename__ = "product_attribute_values"
    __table_args__ = (
        Index("ix_pav_attr_int", "attribute_id", "value_int"),
        Index("ix_pav_attr_decimal", "attribute_id", "value_decimal"),
        Index("ix_pav_attr_text", "attribute_id", "value_text"),
        Index("ix_pav_attr_bool", "attribute_id", "value_bool"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    attribute_id: Mapped[int] = mapped_column(
        ForeignKey("attribute_definitions.id", ondelete="CASCADE"), index=True
    )

    value_text: Mapped[str | None] = mapped_column(String(255))
    value_int: Mapped[int | None] = mapped_column(BigInteger)
    value_decimal: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    value_bool: Mapped[bool | None] = mapped_column(Boolean)

    product: Mapped[Product] = relationship(back_populates="attribute_values")
    attribute: Mapped[AttributeDefinition] = relationship()

    @property
    def typed_value(self) -> Any:
        if self.value_int is not None:
            return self.value_int
        if self.value_decimal is not None:
            return float(self.value_decimal)
        if self.value_bool is not None:
            return self.value_bool
        return self.value_text


class ProductMedia(Base):
    __tablename__ = "product_media"

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    variant_id: Mapped[int | None] = mapped_column(
        ForeignKey("product_variants.id", ondelete="CASCADE"), index=True
    )
    storage_key: Mapped[str | None] = mapped_column(String(500))
    url: Mapped[str] = mapped_column(String(1000))
    media_type: Mapped[str] = mapped_column(String(30), default="image")
    alt_text: Mapped[str | None] = mapped_column(String(255))
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )

    product: Mapped[Product] = relationship(back_populates="media")


class ProductRelation(Base):
    """Links compatible accessories, related products, and optional add-on services."""

    __tablename__ = "product_relations"
    __table_args__ = (
        UniqueConstraint(
            "product_id",
            "related_product_id",
            "relation_type",
            name="uq_product_relation_unique",
        ),
        CheckConstraint(
            "relation_type IN ('compatible_accessory', 'related', 'addon')",
            name="ck_product_relation_type",
        ),
        CheckConstraint("product_id <> related_product_id", name="ck_product_no_self_relation"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    related_product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), index=True
    )
    relation_type: Mapped[str] = mapped_column(String(30), index=True)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)

    product: Mapped[Product] = relationship(
        foreign_keys=[product_id], back_populates="relations"
    )
    related_product: Mapped[Product] = relationship(foreign_keys=[related_product_id])
