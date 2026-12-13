"""Phase 6 tables: shipments, returns, return_items, warranties, warranty_claims.

Revision ID: 0007_phase6_fulfillment
Revises: 0006_phase5_orders_payments
Create Date: 2026-12-13
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "0007_phase6_fulfillment"
down_revision: Union[str, Sequence[str], None] = "0006_phase5_orders_payments"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "shipments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("carrier_code", sa.String(length=50), nullable=False, server_default="standard"),
        sa.Column("tracking_number", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="shipped"),
        sa.Column("shipped_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refused_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refusal_reason", sa.String(length=255), nullable=True),
        sa.Column(
            "events_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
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
            "status IN ('packed', 'shipped', 'in_transit', 'out_for_delivery', 'delivered', 'refused', 'returned_to_sender')",
            name="ck_shipments_status",
        ),
    )
    op.create_index("ix_shipments_order_id", "shipments", ["order_id"])
    op.create_index("ix_shipments_tracking_number", "shipments", ["tracking_number"], unique=True)
    op.create_index("ix_shipments_status", "shipments", ["status"])

    op.create_table(
        "returns",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("return_number", sa.String(length=60), nullable=False),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("return_type", sa.String(length=20), nullable=False, server_default="refund"),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="requested"),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("refund_amount_minor", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "replacement_order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("admin_notes", sa.Text(), nullable=True),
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
        sa.CheckConstraint("return_type IN ('refund', 'replacement')", name="ck_returns_type"),
        sa.CheckConstraint(
            "status IN ('requested', 'approved', 'rejected', 'received', 'inspected', 'completed')",
            name="ck_returns_status",
        ),
        sa.CheckConstraint("refund_amount_minor >= 0", name="ck_returns_refund_nonneg"),
    )
    op.create_index("ix_returns_return_number", "returns", ["return_number"], unique=True)
    op.create_index("ix_returns_order_id", "returns", ["order_id"])
    op.create_index("ix_returns_user_id", "returns", ["user_id"])
    op.create_index("ix_returns_status", "returns", ["status"])
    op.create_index("ix_returns_replacement_order_id", "returns", ["replacement_order_id"])

    op.create_table(
        "return_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "return_id",
            sa.Integer(),
            sa.ForeignKey("returns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "order_item_id",
            sa.Integer(),
            sa.ForeignKey("order_items.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "serial_number_id",
            sa.Integer(),
            sa.ForeignKey("serial_numbers.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("quantity", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("reported_condition", sa.String(length=20), nullable=False),
        sa.Column("inspected_condition", sa.String(length=20), nullable=True),
        sa.Column("restock_decision", sa.String(length=20), nullable=True),
        sa.CheckConstraint("quantity > 0", name="ck_return_items_qty_pos"),
        sa.CheckConstraint(
            "reported_condition IN ('unopened', 'opened', 'defective')",
            name="ck_return_items_reported_cond",
        ),
        sa.CheckConstraint(
            "inspected_condition IS NULL OR inspected_condition IN ('unopened', 'opened', 'defective')",
            name="ck_return_items_inspected_cond",
        ),
        sa.CheckConstraint(
            "restock_decision IS NULL OR restock_decision IN ('restock', 'mark_defective', 'scrap')",
            name="ck_return_items_restock_decision",
        ),
    )
    op.create_index("ix_return_items_return_id", "return_items", ["return_id"])
    op.create_index("ix_return_items_order_item_id", "return_items", ["order_item_id"])
    op.create_index("ix_return_items_serial_number_id", "return_items", ["serial_number_id"])

    op.create_table(
        "warranties",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("warranty_number", sa.String(length=60), nullable=False),
        sa.Column(
            "order_id",
            sa.Integer(),
            sa.ForeignKey("orders.id", ondelete="CASCADE"),
            nullable=False,
        ),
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
            nullable=True,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("base_months", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("extended_months", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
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
        sa.CheckConstraint("status IN ('active', 'expired', 'voided')", name="ck_warranties_status"),
        sa.CheckConstraint("base_months >= 0", name="ck_warranties_base_nonneg"),
        sa.CheckConstraint("extended_months >= 0", name="ck_warranties_ext_nonneg"),
    )
    op.create_index("ix_warranties_warranty_number", "warranties", ["warranty_number"], unique=True)
    op.create_index("ix_warranties_order_id", "warranties", ["order_id"])
    op.create_index("ix_warranties_order_item_id", "warranties", ["order_item_id"])
    op.create_index("ix_warranties_serial_number_id", "warranties", ["serial_number_id"])
    op.create_index("ix_warranties_user_id", "warranties", ["user_id"])
    op.create_index("ix_warranties_ends_at", "warranties", ["ends_at"])
    op.create_index("ix_warranties_status", "warranties", ["status"])

    op.create_table(
        "warranty_claims",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("claim_number", sa.String(length=60), nullable=False),
        sa.Column(
            "warranty_id",
            sa.Integer(),
            sa.ForeignKey("warranties.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("issue_description", sa.Text(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="submitted"),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column(
            "replacement_serial_id",
            sa.Integer(),
            sa.ForeignKey("serial_numbers.id", ondelete="SET NULL"),
            nullable=True,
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
            "status IN ('submitted', 'under_review', 'approved', 'in_repair', 'replaced', 'rejected', 'closed')",
            name="ck_warranty_claims_status",
        ),
    )
    op.create_index("ix_warranty_claims_claim_number", "warranty_claims", ["claim_number"], unique=True)
    op.create_index("ix_warranty_claims_warranty_id", "warranty_claims", ["warranty_id"])
    op.create_index("ix_warranty_claims_user_id", "warranty_claims", ["user_id"])
    op.create_index("ix_warranty_claims_status", "warranty_claims", ["status"])


def downgrade() -> None:
    op.drop_table("warranty_claims")
    op.drop_table("warranties")
    op.drop_table("return_items")
    op.drop_table("returns")
    op.drop_table("shipments")
