from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from fpdf import FPDF
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models.order import Invoice, Order, OrderItem, OrderItemSerial
from app.services import settings_service


def _format_money(minor: int, currency: str = "INR", minor_unit: int = 2) -> str:
    if minor_unit == 0:
        return f"{currency} {minor:,}"
    factor = 10**minor_unit
    sign = "-" if minor < 0 else ""
    abs_val = abs(minor)
    whole = abs_val // factor
    frac = abs_val % factor
    return f"{sign}{currency} {whole:,}.{frac:0{minor_unit}d}"


def _build_invoice_snapshot(db: Session, order: Order) -> dict[str, Any]:
    store = settings_service.get_store_settings(db)

    # Map parent_order_item_id -> total extra warranty months from attached extended-warranty add-ons
    extra_warranty_by_parent: dict[int, int] = {}
    for item in order.items:
        if item.parent_order_item_id and item.extra_warranty_months_snapshot > 0:
            extra_warranty_by_parent[item.parent_order_item_id] = (
                extra_warranty_by_parent.get(item.parent_order_item_id, 0)
                + item.extra_warranty_months_snapshot
            )

    lines: list[dict[str, Any]] = []
    for item in order.items:
        active_serials = [
            {
                "serial_value": s.serial_number.serial_value,
                "serial_type": s.serial_number.serial_type,
            }
            for s in item.serial_assignments
            if s.released_at is None
        ]
        base_months = item.warranty_months_snapshot
        ext_months = extra_warranty_by_parent.get(item.id, 0)
        lines.append(
            {
                "order_item_id": item.id,
                "sku": item.sku_snapshot,
                "title": item.title_snapshot,
                "product_type": item.product_type,
                "quantity": item.quantity,
                "unit_price_minor": item.unit_price_minor,
                "discount_minor": item.discount_minor,
                "tax_rate_bps": item.tax_rate_bps,
                "tax_minor": item.tax_minor,
                "line_total_minor": item.line_total_minor,
                "serial_numbers": active_serials,
                "warranty": {
                    "base_months": base_months,
                    "extended_months": ext_months,
                    "total_months": base_months + ext_months,
                },
                "return_window_days": item.return_window_days_snapshot,
            }
        )

    return {
        "seller": {
            "store_name": store.store_name,
            "currency_code": order.currency_code,
            "currency_minor_unit": store.currency_minor_unit,
        },
        "order_number": order.order_number,
        "order_status": order.status,
        "payment_status": order.payment_status,
        "payment_provider": order.payment_provider,
        "billing_address": order.billing_address_snapshot,
        "shipping_address": order.shipping_address_snapshot,
        "shipping_method": order.shipping_method_snapshot,
        "coupon_code": order.coupon_code,
        "tax_inclusive": order.tax_inclusive,
        "subtotal_minor": order.subtotal_minor,
        "discount_minor": order.discount_minor,
        "tax_minor": order.tax_minor,
        "shipping_minor": order.shipping_minor,
        "cod_fee_minor": order.cod_fee_minor,
        "total_minor": order.total_minor,
        "items": lines,
    }


def get_or_generate_invoice(db: Session, order_id: int) -> Invoice:
    order = db.execute(
        select(Order)
        .where(Order.id == order_id)
        .options(
            selectinload(Order.items)
            .selectinload(OrderItem.serial_assignments)
            .selectinload(OrderItemSerial.serial_number),
            selectinload(Order.invoice),
        )
        .execution_options(populate_existing=True)
    ).scalar_one()

    snapshot = _build_invoice_snapshot(db, order)
    invoice = order.invoice
    if invoice is None:
        ts = datetime.now(timezone.utc).strftime("%Y%m%d")
        invoice = Invoice(
            invoice_number=f"INV-{ts}-{order.id:06d}",
            order_id=order.id,
            snapshot_json=snapshot,
        )
        db.add(invoice)
    else:
        # Keep invoice snapshot current as serials are assigned during packing or COD is collected
        invoice.snapshot_json = snapshot

    db.commit()
    db.refresh(invoice)
    return invoice


def render_invoice_pdf(invoice: Invoice) -> bytes:
    """Render a clean, lightweight PDF invoice with serial numbers and warranty coverage."""
    data = invoice.snapshot_json
    seller = data.get("seller", {})
    currency = seller.get("currency_code", "INR")
    minor_unit = int(seller.get("currency_minor_unit", 2))

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    # Header
    pdf.set_font("Helvetica", "B", 16)
    pdf.cell(0, 10, f"{seller.get('store_name', 'Store')} - Tax Invoice", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 10)
    pdf.cell(0, 6, f"Invoice #: {invoice.invoice_number}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(0, 6, f"Order #: {data.get('order_number', '')}", new_x="LMARGIN", new_y="NEXT")
    pdf.cell(
        0,
        6,
        f"Issued: {invoice.issued_at.strftime('%Y-%m-%d %H:%M UTC')}  |  "
        f"Payment: {data.get('payment_provider', '').upper()} ({data.get('payment_status', '')})",
        new_x="LMARGIN",
        new_y="NEXT",
    )
    pdf.ln(4)

    # Addresses
    ship = data.get("shipping_address", {})
    pdf.set_font("Helvetica", "B", 10)
    pdf.cell(0, 6, "Ship To:", new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 9)
    addr_line = ", ".join(
        filter(
            None,
            [
                ship.get("recipient_name"),
                ship.get("line1"),
                ship.get("line2"),
                ship.get("city"),
                ship.get("state"),
                ship.get("postal_code"),
                ship.get("country_code"),
            ],
        )
    )
    pdf.multi_cell(0, 5, f"{addr_line} (Phone: {ship.get('phone', '-')})")
    pdf.ln(4)

    # Line items header
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(75, 7, "Item / SKU", border=1)
    pdf.cell(15, 7, "Qty", border=1, align="R")
    pdf.cell(35, 7, "Unit Price", border=1, align="R")
    pdf.cell(30, 7, "Tax", border=1, align="R")
    pdf.cell(35, 7, "Line Total", border=1, align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "", 9)
    for item in data.get("items", []):
        label = f"{item['title']} ({item['sku']})"[:42]
        pdf.cell(75, 7, label, border=1)
        pdf.cell(15, 7, str(item["quantity"]), border=1, align="R")
        pdf.cell(35, 7, _format_money(item["unit_price_minor"], currency, minor_unit), border=1, align="R")
        pdf.cell(30, 7, _format_money(item["tax_minor"], currency, minor_unit), border=1, align="R")
        pdf.cell(
            35,
            7,
            _format_money(item["line_total_minor"], currency, minor_unit),
            border=1,
            align="R",
            new_x="LMARGIN",
            new_y="NEXT",
        )

        # Serial / IMEI & Warranty sub-line
        serials = [s["serial_value"] for s in item.get("serial_numbers", [])]
        war = item.get("warranty", {})
        meta_parts = []
        if serials:
            meta_parts.append(f"Serial/IMEI: {', '.join(serials)}")
        if war.get("total_months", 0) > 0:
            meta_parts.append(
                f"Warranty: {war['total_months']} mo "
                f"(base {war['base_months']} + ext {war['extended_months']})"
            )
        if item.get("return_window_days", 0) > 0:
            meta_parts.append(f"Return window: {item['return_window_days']} days")
        if meta_parts:
            pdf.set_font("Helvetica", "I", 8)
            pdf.multi_cell(190, 5, "  " + " | ".join(meta_parts), border="LRB")
            pdf.set_font("Helvetica", "", 9)

    pdf.ln(4)

    # Totals
    totals = [
        ("Subtotal", data.get("subtotal_minor", 0)),
        ("Discount", -data.get("discount_minor", 0)),
        (
            "Tax (included)" if data.get("tax_inclusive") else "Tax",
            data.get("tax_minor", 0),
        ),
        ("Shipping", data.get("shipping_minor", 0)),
        ("COD Fee", data.get("cod_fee_minor", 0)),
    ]
    for label, amount in totals:
        pdf.cell(145, 6, label, align="R")
        pdf.cell(45, 6, _format_money(amount, currency, minor_unit), align="R", new_x="LMARGIN", new_y="NEXT")

    pdf.set_font("Helvetica", "B", 11)
    pdf.cell(145, 8, "Grand Total", align="R")
    pdf.cell(
        45,
        8,
        _format_money(data.get("total_minor", 0), currency, minor_unit),
        align="R",
        new_x="LMARGIN",
        new_y="NEXT",
    )

    return bytes(pdf.output())
