"""Phase 3 inventory tables: inventory_items, serial_numbers, stock_reservations, inventory_adjustments.

Revision ID: 0004_phase3_inventory
Revises: 0003_phase2_catalog
Create Date: 2026-12-13
"""

from __future__ import annotations

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "0004_phase3_inventory"
down_revision: Union[str, Sequence[str], None] = "0003_phase2_catalog"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "inventory_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "vendor_id",
            sa.Integer(),
            sa.ForeignKey("vendors.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("on_hand", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reserved", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("low_stock_threshold", sa.Integer(), nullable=False, server_default="5"),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("on_hand >= 0", name="ck_inventory_on_hand_nonneg"),
        sa.CheckConstraint("reserved >= 0", name="ck_inventory_reserved_nonneg"),
        sa.CheckConstraint("reserved <= on_hand", name="ck_inventory_reserved_lte_on_hand"),
        sa.CheckConstraint("low_stock_threshold >= 0", name="ck_inventory_threshold_nonneg"),
    )
    op.create_index("ix_inventory_items_variant_id", "inventory_items", ["variant_id"], unique=True)
    op.create_index("ix_inventory_items_vendor_id", "inventory_items", ["vendor_id"])

    op.create_table(
        "serial_numbers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("serial_value", sa.String(length=120), nullable=False),
        sa.Column("serial_type", sa.String(length=20), nullable=False, server_default="serial"),
        sa.Column("status", sa.String(length=30), nullable=False, server_default="in_stock"),
        sa.Column("notes", sa.Text(), nullable=True),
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
        sa.CheckConstraint("serial_type IN ('serial', 'imei')", name="ck_serial_type"),
        sa.CheckConstraint(
            "status IN ('in_stock', 'allocated', 'shipped', 'delivered', 'returned', 'defective', 'scrapped')",
            name="ck_serial_status",
        ),
    )
    op.create_index("ix_serial_numbers_variant_id", "serial_numbers", ["variant_id"])
    op.create_index("ix_serial_numbers_serial_value", "serial_numbers", ["serial_value"], unique=True)
    op.create_index("ix_serial_numbers_status", "serial_numbers", ["status"])
    op.create_index("ix_serial_variant_status", "serial_numbers", ["variant_id", "status"])

    op.create_table(
        "stock_reservations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("hold_token", sa.String(length=100), nullable=False),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="active"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.func.now(),
        ),
        sa.CheckConstraint("quantity > 0", name="ck_reservation_qty_pos"),
        sa.CheckConstraint(
            "status IN ('active', 'committed', 'released', 'expired')",
            name="ck_reservation_status",
        ),
    )
    op.create_index("ix_stock_reservations_variant_id", "stock_reservations", ["variant_id"])
    op.create_index("ix_stock_reservations_user_id", "stock_reservations", ["user_id"])
    op.create_index("ix_stock_reservations_hold_token", "stock_reservations", ["hold_token"])
    op.create_index("ix_stock_reservations_status", "stock_reservations", ["status"])
    op.create_index("ix_stock_reservations_expires_at", "stock_reservations", ["expires_at"])
    op.create_index(
        "ix_reservation_status_expires", "stock_reservations", ["status", "expires_at"]
    )

    op.create_table(
        "inventory_adjustments",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "variant_id",
            sa.Integer(),
            sa.ForeignKey("product_variants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("delta", sa.Integer(), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("reference_type", sa.String(length=50), nullable=True),
        sa.Column("reference_id", sa.String(length=100), nullable=True),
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
        sa.CheckConstraint(
            "reason IN ('restock', 'damage', 'audit', 'order_commit', 'return_restock', 'refused_delivery', 'cancellation')",
            name="ck_inventory_adjustment_reason",
        ),
    )
    op.create_index("ix_inventory_adjustments_variant_id", "inventory_adjustments", ["variant_id"])
    op.create_index("ix_inventory_adjustments_reason", "inventory_adjustments", ["reason"])
    op.create_index(
        "ix_inventory_adjustments_actor_user_id", "inventory_adjustments", ["actor_user_id"]
    )
    op.create_index(
        "ix_inventory_adjustments_created_at", "inventory_adjustments", ["created_at"]
    )


def downgrade() -> None:
    op.drop_table("inventory_adjustments")
    op.drop_table("stock_reservations")
    op.drop_table("serial_numbers")
    op.drop_table("inventory_items")
