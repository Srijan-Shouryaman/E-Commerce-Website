"""Phase 5 tables: addresses, shipping zones/rates, orders, order items/serials/history, invoices, payments.

Revision ID: 0006_phase5_orders_payments
Revises: 0005_phase4_cart_pricing
Create Date: 2026-12-13
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0006_phase5_orders_payments"
down_revision: Union[str, Sequence[str], None] = "0005_phase4_cart_pricing"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "addresses",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("label", sa.String(length=60), nullable=True),
        sa.Column("recipient_name", sa.String(length=150), nullable=False),
        sa.Column("phone", sa.String(length=30), nullable=False),
        sa.Column("line1", sa.String(length=255), nullable=False),
        sa.Column("line2", sa.String(length=255), nullable=True),
        sa.Column("city", sa.String(length=120), nullable=False),
        sa.Column("state", sa.String(length=120), nullable=False),
        sa.Column("postal_code", sa.String(length=30), nullable=False),
        sa.Column("country_code", sa.String(length=2), nullable=False, server_default="IN"),
        sa.Column("is_default_shipping", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_default_billing", sa.Boolean(), nullable=False, server_default=sa.false()),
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
    op.create_index("ix_addresses_user_id", "addresses", ["user_id"])
    op.create_index("ix_addresses_postal_code", "addresses", ["postal_code"])

    op.create_table(
        "shipping_zones",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(length=120), nullable=False, unique=True),
        sa.Column(
            "country_codes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("""'["IN"]'::jsonb"""),
        ),
        sa.Column("region_codes", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("postal_patterns", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("cod_supported", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("priority", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_shipping_zones_is_active", "shipping_zones", ["is_active"])

    op.create_table(
        "shipping_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "zone_id",
            sa.Integer(),
            sa.ForeignKey("shipping_zones.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("carrier_code", sa.String(length=50), nullable=False, server_default="standard"),
        sa.Column("rate_type", sa.String(length=30), nullable=False, server_default="flat"),
        sa.Column("base_price_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("per_kg_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("free_above_minor", sa.BigInteger(), nullable=True),
        sa.Column("min_days", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("max_days", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.CheckConstraint(
            "rate_type IN ('flat', 'weight_based', 'order_total_based')",
            name="ck_shipping_rate_type",
        ),
        sa.CheckConstraint("base_price_minor >= 0", name="ck_shipping_base_price"),
        sa.CheckConstraint("per_kg_minor >= 0", name="ck_shipping_per_kg"),
    )
    op.create_index("ix_shipping_rates_zone_id", "shipping_rates", ["zone_id"])
    op.create_index("ix_shipping_rates_is_active", "shipping_rates", ["is_active"])

    op.create_table(
        "orders",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("order_number", sa.String(length=50), nullable=False),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="confirmed"),
        sa.Column(
            "payment_status", sa.String(length=30), nullable=False, server_default="pending_cod"
        ),
        sa.Column("payment_provider", sa.String(length=40), nullable=False, server_default="cod"),
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column("tax_inclusive", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("subtotal_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("discount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tax_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("shipping_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cod_fee_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("total_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("coupon_code", sa.String(length=50), nullable=True),
        sa.Column(
            "shipping_address_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "billing_address_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "shipping_method_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cancelled_reason", sa.String(length=255), nullable=True),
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
            "status IN ('pending', 'confirmed', 'processing', 'packed', 'shipped', "
            "'out_for_delivery', 'delivered', 'refused', 'cancelled', 'returned')",
            name="ck_orders_status",
        ),
        sa.CheckConstraint(
            "payment_status IN ('unpaid', 'pending_cod', 'paid', 'partially_refunded', 'refunded', 'failed', 'voided')",
            name="ck_orders_payment_status",
        ),
        sa.CheckConstraint("total_minor >= 0", name="ck_orders_total_nonneg"),
    )
    op.create_index("ix_orders_order_number", "orders", ["order_number"], unique=True)
    op.create_index("ix_orders_user_id", "orders", ["user_id"])
    op.create_index("ix_orders_status", "orders", ["status"])
    op.create_index("ix_orders_payment_status", "orders", ["payment_status"])
    op.create_index("ix_orders_created_at", "orders", ["created_at"])

    op.create_table(
        "order_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "vendor_id",
            sa.Integer(),
            sa.ForeignKey("vendors.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "product_id",
            sa.Integer(),
            sa.ForeignKey("products.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "parent_order_item_id",
            sa.Integer(),
            sa.ForeignKey("order_items.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("product_type", sa.String(length=20), nullable=False),
        sa.Column("service_kind", sa.String(length=50), nullable=True),
        sa.Column("sku_snapshot", sa.String(length=100), nullable=False),
        sa.Column("title_snapshot", sa.String(length=300), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("unit_price_minor", sa.BigInteger(), nullable=False),
        sa.Column("discount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("tax_rate_bps", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tax_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("line_total_minor", sa.BigInteger(), nullable=False),
        sa.Column("requires_serial", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("warranty_months_snapshot", sa.Integer(), nullable=False, server_default="0"),
        sa.Column(
            "extra_warranty_months_snapshot", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "return_window_days_snapshot", sa.Integer(), nullable=False, server_default="0"
        ),
        sa.Column(
            "digital_delivery_meta_snapshot",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("digital_released_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_order_items_qty_pos"),
        sa.CheckConstraint("unit_price_minor >= 0", name="ck_order_items_unit_price"),
    )
    op.create_index("ix_order_items_order_id", "order_items", ["order_id"])
    op.create_index("ix_order_items_vendor_id", "order_items", ["vendor_id"])
    op.create_index("ix_order_items_product_id", "order_items", ["product_id"])
    op.create_index("ix_order_items_variant_id", "order_items", ["variant_id"])
    op.create_index("ix_order_items_parent_order_item_id", "order_items", ["parent_order_item_id"])

    op.create_table(
        "order_item_serials",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_item_id",
            sa.Integer(),
            sa.ForeignKey("order_items.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "serial_number_id",
            sa.Integer(),
            sa.ForeignKey("serial_numbers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "assigned_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "assigned_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_order_item_serials_order_item_id", "order_item_serials", ["order_item_id"])
    op.create_index(
        "ix_order_item_serials_serial_number_id", "order_item_serials", ["serial_number_id"]
    )
    # Physical DB guarantee: a serial/IMEI cannot be actively assigned to two orders at once
    op.execute(
        "CREATE UNIQUE INDEX uq_active_serial_assignment "
        "ON order_item_serials (serial_number_id) WHERE released_at IS NULL"
    )

    op.create_table(
        "order_status_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("from_status", sa.String(length=30), nullable=True),
        sa.Column("to_status", sa.String(length=30), nullable=False),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
    )
    op.create_index("ix_order_status_history_order_id", "order_status_history", ["order_id"])

    op.create_table(
        "invoices",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("invoice_number", sa.String(length=60), nullable=False),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "issued_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.Column("snapshot_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    )
    op.create_index("ix_invoices_invoice_number", "invoices", ["invoice_number"], unique=True)
    op.create_index("ix_invoices_order_id", "invoices", ["order_id"], unique=True)

    op.create_table(
        "payments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(length=40), nullable=False, server_default="cod"),
        sa.Column("provider_reference", sa.String(length=120), nullable=True),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="pending"),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("refunded_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("cod_fee_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("currency_code", sa.String(length=3), nullable=False, server_default="INR"),
        sa.Column(
            "collected_by_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("collected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata_json",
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
        sa.CheckConstraint(
            "status IN ('pending', 'authorized', 'captured', 'failed', 'voided', 'partially_refunded', 'refunded')",
            name="ck_payments_status",
        ),
        sa.CheckConstraint("amount_minor >= 0", name="ck_payments_amount_nonneg"),
        sa.CheckConstraint("refunded_minor >= 0", name="ck_payments_refunded_nonneg"),
    )
    op.create_index("ix_payments_order_id", "payments", ["order_id"])
    op.create_index("ix_payments_provider", "payments", ["provider"])
    op.create_index("ix_payments_provider_reference", "payments", ["provider_reference"])
    op.create_index("ix_payments_status", "payments", ["status"])

    op.create_table(
        "payment_transactions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "payment_id",
            sa.Integer(),
            sa.ForeignKey("payments.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("return_id", sa.Integer(), nullable=True),
        sa.Column("tx_type", sa.String(length=30), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="succeeded"),
        sa.Column("reference", sa.String(length=120), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "actor_user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint(
            "tx_type IN ('initiate', 'cod_collection', 'capture', 'manual_refund', 'gateway_refund', 'void')",
            name="ck_payment_tx_type",
        ),
        sa.CheckConstraint("amount_minor >= 0", name="ck_payment_tx_amount_nonneg"),
    )
    op.create_index("ix_payment_transactions_payment_id", "payment_transactions", ["payment_id"])
    op.create_index("ix_payment_transactions_order_id", "payment_transactions", ["order_id"])
    op.create_index("ix_payment_transactions_return_id", "payment_transactions", ["return_id"])
    op.create_index("ix_payment_transactions_tx_type", "payment_transactions", ["tx_type"])


def downgrade() -> None:
    op.drop_table("payment_transactions")
    op.drop_table("payments")
    op.drop_table("invoices")
    op.drop_table("order_status_history")
    op.drop_table("order_item_serials")
    op.drop_table("order_items")
    op.drop_table("orders")
    op.drop_table("shipping_rates")
    op.drop_table("shipping_zones")
    op.drop_table("addresses")
