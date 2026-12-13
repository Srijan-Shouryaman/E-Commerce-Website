"""Phase 2 catalog tables: categories, brands, typed attributes, products, variants, media, relations.

Revision ID: 0003_phase2_catalog
Revises: 0002_phase1_platform_core
Create Date: 2026-12-13
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0003_phase2_catalog"
down_revision: Union[str, Sequence[str], None] = "0002_phase1_platform_core"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "categories",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "parent_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("compare_enabled", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_categories_slug", "categories", ["slug"], unique=True)
    op.create_index("ix_categories_parent_id", "categories", ["parent_id"])
    op.create_index("ix_categories_is_active", "categories", ["is_active"])

    op.create_table(
        "attribute_definitions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("data_type", sa.String(length=20), nullable=False),
        sa.Column("unit", sa.String(length=30), nullable=True),
        sa.Column("allowed_values", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("is_filterable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_comparable", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_variant_axis", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.create_index("ix_attribute_definitions_code", "attribute_definitions", ["code"], unique=True)

    op.create_table(
        "category_attributes",
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "attribute_id",
            sa.Integer(),
            sa.ForeignKey("attribute_definitions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("is_required", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "brands",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("slug", sa.String(length=120), nullable=False),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_brands_slug", "brands", ["slug"], unique=True)
    op.create_index("ix_brands_is_active", "brands", ["is_active"])

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "vendor_id",
            sa.Integer(),
            sa.ForeignKey("vendors.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "category_id",
            sa.Integer(),
            sa.ForeignKey("categories.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "brand_id",
            sa.Integer(),
            sa.ForeignKey("brands.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("product_type", sa.String(length=20), nullable=False, server_default="physical"),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("slug", sa.String(length=255), nullable=False),
        sa.Column("short_description", sa.String(length=500), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("requires_serial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("warranty_months", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("return_window_days", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("service_kind", sa.String(length=50), nullable=True),
        sa.Column("extra_warranty_months", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "tax_class_code", sa.String(length=50), nullable=False, server_default="standard"
        ),
        sa.Column("digital_delivery_meta", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "product_type IN ('physical', 'digital', 'service')", name="ck_products_type"
        ),
        sa.CheckConstraint("warranty_months >= 0", name="ck_products_warranty_months"),
        sa.CheckConstraint("return_window_days >= 0", name="ck_products_return_window_days"),
        sa.CheckConstraint(
            "extra_warranty_months >= 0", name="ck_products_extra_warranty_months"
        ),
    )
    op.create_index("ix_products_vendor_id", "products", ["vendor_id"])
    op.create_index("ix_products_category_id", "products", ["category_id"])
    op.create_index("ix_products_brand_id", "products", ["brand_id"])
    op.create_index("ix_products_product_type", "products", ["product_type"])
    op.create_index("ix_products_name", "products", ["name"])
    op.create_index("ix_products_slug", "products", ["slug"], unique=True)
    op.create_index("ix_products_is_active", "products", ["is_active"])
    op.create_index("ix_products_tax_class_code", "products", ["tax_class_code"])

    op.create_table(
        "product_variants",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("sku", sa.String(length=100), nullable=False),
        sa.Column("barcode", sa.String(length=100), nullable=True),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("price_minor", sa.BigInteger(), nullable=False),
        sa.Column("compare_at_price_minor", sa.BigInteger(), nullable=True),
        sa.Column("cost_minor", sa.BigInteger(), nullable=True),
        sa.Column("weight_grams", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column(
            "option_values",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("price_minor >= 0", name="ck_variants_price_minor"),
        sa.CheckConstraint("weight_grams >= 0", name="ck_variants_weight_grams"),
    )
    op.create_index("ix_product_variants_product_id", "product_variants", ["product_id"])
    op.create_index("ix_product_variants_sku", "product_variants", ["sku"], unique=True)
    op.create_index("ix_product_variants_barcode", "product_variants", ["barcode"])
    op.create_index("ix_product_variants_is_active", "product_variants", ["is_active"])

    op.create_table(
        "product_attribute_values",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "attribute_id",
            sa.Integer(),
            sa.ForeignKey("attribute_definitions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("value_text", sa.String(length=255), nullable=True),
        sa.Column("value_int", sa.BigInteger(), nullable=True),
        sa.Column("value_decimal", sa.Numeric(14, 4), nullable=True),
        sa.Column("value_bool", sa.Boolean(), nullable=True),
    )
    op.create_index("ix_pav_product_id", "product_attribute_values", ["product_id"])
    op.create_index("ix_pav_variant_id", "product_attribute_values", ["variant_id"])
    op.create_index("ix_pav_attribute_id", "product_attribute_values", ["attribute_id"])
    op.create_index("ix_pav_attr_int", "product_attribute_values", ["attribute_id", "value_int"])
    op.create_index(
        "ix_pav_attr_decimal", "product_attribute_values", ["attribute_id", "value_decimal"]
    )
    op.create_index("ix_pav_attr_text", "product_attribute_values", ["attribute_id", "value_text"])
    op.create_index("ix_pav_attr_bool", "product_attribute_values", ["attribute_id", "value_bool"])
    op.execute(
        "CREATE UNIQUE INDEX uq_pav_product_variant_attr "
        "ON product_attribute_values (product_id, COALESCE(variant_id, 0), attribute_id)"
    )

    op.create_table(
        "product_media",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("storage_key", sa.String(length=500), nullable=True),
        sa.Column("url", sa.String(length=1000), nullable=False),
        sa.Column("media_type", sa.String(length=30), nullable=False, server_default="image"),
        sa.Column("alt_text", sa.String(length=255), nullable=True),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_primary", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_product_media_product_id", "product_media", ["product_id"])
    op.create_index("ix_product_media_variant_id", "product_media", ["variant_id"])

    op.create_table(
        "product_relations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "related_product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("relation_type", sa.String(length=30), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.UniqueConstraint(
            "product_id",
            "related_product_id",
            "relation_type",
            name="uq_product_relation_unique",
        ),
        sa.CheckConstraint(
            "relation_type IN ('compatible_accessory', 'related', 'addon')",
            name="ck_product_relation_type",
        ),
        sa.CheckConstraint("product_id <> related_product_id", name="ck_product_no_self_relation"),
    )
    op.create_index("ix_product_relations_product_id", "product_relations", ["product_id"])
    op.create_index(
        "ix_product_relations_related_product_id", "product_relations", ["related_product_id"]
    )
    op.create_index("ix_product_relations_type", "product_relations", ["relation_type"])


def downgrade() -> None:
    op.drop_table("product_relations")
    op.drop_table("product_media")
    op.drop_table("product_attribute_values")
    op.drop_table("product_variants")
    op.drop_table("products")
    op.drop_table("brands")
    op.drop_table("category_attributes")
    op.drop_table("attribute_definitions")
    op.drop_table("categories")
