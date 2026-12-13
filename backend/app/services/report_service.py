from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.inventory import InventoryItem
from app.models.order import Order, OrderItem
from app.models.payment import Payment
from app.schemas.report import SalesReportRead, TopSkuSalesRead
from app.services import settings_service


def get_sales_report(
    db: Session,
    *,
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    top_n: int = 10,
) -> SalesReportRead:
    store = settings_service.get_store_settings(db)
    order_filters = []
    if start_at is not None:
        order_filters.append(Order.created_at >= start_at)
    if end_at is not None:
        order_filters.append(Order.created_at <= end_at)

    valid_sales_filters = [*order_filters, Order.status.notin_(("cancelled", "refused"))]

    agg = db.execute(
        select(
            func.count(Order.id),
            func.coalesce(func.sum(Order.total_minor), 0),
            func.coalesce(func.sum(Order.discount_minor), 0),
            func.coalesce(func.sum(Order.tax_minor), 0),
            func.coalesce(func.sum(Order.shipping_minor), 0),
            func.coalesce(func.sum(Order.cod_fee_minor), 0),
        ).where(*valid_sales_filters)
    ).one()

    total_orders_all = int(
        db.execute(select(func.count(Order.id)).where(*order_filters)).scalar_one()
    )
    gross_sales = int(agg[1])
    total_discount = int(agg[2])
    total_tax = int(agg[3])
    total_shipping = int(agg[4])
    total_cod_fee = int(agg[5])

    # Refunds & COD payment breakdown
    pay_filters = []
    if start_at is not None:
        pay_filters.append(Order.created_at >= start_at)
    if end_at is not None:
        pay_filters.append(Order.created_at <= end_at)

    total_refunded = int(
        db.execute(
            select(func.coalesce(func.sum(Payment.refunded_minor), 0))
            .join(Order, Order.id == Payment.order_id)
            .where(*pay_filters)
        ).scalar_one()
    )
    cod_collected = int(
        db.execute(
            select(func.coalesce(func.sum(Payment.amount_minor), 0))
            .join(Order, Order.id == Payment.order_id)
            .where(
                *pay_filters,
                Payment.provider == "cod",
                Payment.status.in_(("captured", "partially_refunded", "refunded")),
            )
        ).scalar_one()
    )
    cod_pending = int(
        db.execute(
            select(func.coalesce(func.sum(Payment.amount_minor), 0))
            .join(Order, Order.id == Payment.order_id)
            .where(
                *pay_filters,
                Payment.provider == "cod",
                Payment.status == "pending",
            )
        ).scalar_one()
    )

    by_status = {
        row[0]: int(row[1])
        for row in db.execute(
            select(Order.status, func.count(Order.id)).where(*order_filters).group_by(Order.status)
        ).all()
    }
    by_payment_status = {
        row[0]: int(row[1])
        for row in db.execute(
            select(Order.payment_status, func.count(Order.id))
            .where(*order_filters)
            .group_by(Order.payment_status)
        ).all()
    }

    low_stock_count = int(
        db.execute(
            select(func.count(InventoryItem.id)).where(
                (InventoryItem.on_hand - InventoryItem.reserved)
                <= InventoryItem.low_stock_threshold
            )
        ).scalar_one()
    )

    top_rows = db.execute(
        select(
            OrderItem.variant_id,
            OrderItem.sku_snapshot,
            OrderItem.title_snapshot,
            func.sum(OrderItem.quantity).label("units"),
            func.sum(OrderItem.line_total_minor).label("rev"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .where(*valid_sales_filters)
        .group_by(OrderItem.variant_id, OrderItem.sku_snapshot, OrderItem.title_snapshot)
        .order_by(func.sum(OrderItem.line_total_minor).desc())
        .limit(top_n)
    ).all()

    return SalesReportRead(
        currency_code=store.currency_code,
        total_orders=total_orders_all,
        gross_sales_minor=gross_sales,
        total_discount_minor=total_discount,
        total_tax_minor=total_tax,
        total_shipping_minor=total_shipping,
        total_cod_fee_minor=total_cod_fee,
        total_refunded_minor=total_refunded,
        net_revenue_minor=max(0, gross_sales - total_refunded),
        cod_collected_minor=cod_collected,
        cod_pending_minor=cod_pending,
        refused_orders_count=by_status.get("refused", 0),
        low_stock_variants_count=low_stock_count,
        orders_by_status=by_status,
        orders_by_payment_status=by_payment_status,
        top_skus=[
            TopSkuSalesRead(
                variant_id=int(r[0]),
                sku=r[1],
                title=r[2],
                units_sold=int(r[3]),
                revenue_minor=int(r[4]),
            )
            for r in top_rows
        ],
    )
