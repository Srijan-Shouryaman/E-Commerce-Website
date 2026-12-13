from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.adapters.payment import PaymentEligibilityContext, get_payment_provider
from app.core.errors import AppError
from app.models.address import Address
from app.models.cart import Cart, CartItem
from app.models.customer_profile import CustomerProfile
from app.models.inventory import SerialNumber
from app.models.order import Order, OrderItem, OrderItemSerial, OrderStatusHistory
from app.models.payment import Payment, PaymentTransaction
from app.models.product import ProductVariant
from app.models.shipping import ShippingRate
from app.schemas.order import (
    AssignSerialsRequest,
    CheckoutRequest,
    CollectCodRequest,
    DigitalGoodsItemRead,
    ManualRefundRequest,
    OrderCancelRequest,
    OrderDetailRead,
    OrderItemRead,
    OrderItemSerialRead,
    OrderStatusHistoryRead,
    OrderStatusUpdateRequest,
    OrderSummaryRead,
    PaymentRead,
    PaymentTransactionRead,
)
from app.services import (
    audit_service,
    cart_service,
    customer_service,
    idempotency_service,
    inventory_service,
    pricing_service,
    settings_service,
    shipping_zone_service,
)

# Optional domain event hook (wired to the PostgreSQL job queue in Phase 7)
_event_emitter: Callable[[Session, str, dict[str, Any]], None] | None = None


def set_event_emitter(cb: Callable[[Session, str, dict[str, Any]], None] | None) -> None:
    global _event_emitter
    _event_emitter = cb


def emit_event(db: Session, event_type: str, payload: dict[str, Any]) -> None:
    if _event_emitter is not None:
        _event_emitter(db, event_type, payload)


# Valid order state machine transitions
ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    "pending": {"confirmed", "cancelled"},
    "confirmed": {"processing", "packed", "cancelled"},
    "processing": {"packed", "cancelled"},
    "packed": {"shipped", "cancelled"},
    "shipped": {"out_for_delivery", "delivered", "refused"},
    "out_for_delivery": {"delivered", "refused"},
    "delivered": {"returned"},
    "refused": set(),
    "cancelled": set(),
    "returned": set(),
}

OPEN_UNPAID_ORDER_STATUSES = {
    "pending",
    "confirmed",
    "processing",
    "packed",
    "shipped",
    "out_for_delivery",
}


def _address_snapshot(addr: Address) -> dict[str, Any]:
    return {
        "id": addr.id,
        "label": addr.label,
        "recipient_name": addr.recipient_name,
        "phone": addr.phone,
        "line1": addr.line1,
        "line2": addr.line2,
        "city": addr.city,
        "state": addr.state,
        "postal_code": addr.postal_code,
        "country_code": addr.country_code,
    }


def _order_detail_stmt():
    return (
        select(Order)
        .options(
            selectinload(Order.items)
            .selectinload(OrderItem.serial_assignments)
            .selectinload(OrderItemSerial.serial_number),
            selectinload(Order.payments).selectinload(Payment.transactions),
            selectinload(Order.status_history),
        )
        .execution_options(populate_existing=True)
    )


def serialize_order_detail(order: Order) -> OrderDetailRead:
    items_out = [
        OrderItemRead(
            id=i.id,
            vendor_id=i.vendor_id,
            product_id=i.product_id,
            variant_id=i.variant_id,
            parent_order_item_id=i.parent_order_item_id,
            product_type=i.product_type,
            service_kind=i.service_kind,
            sku_snapshot=i.sku_snapshot,
            title_snapshot=i.title_snapshot,
            quantity=i.quantity,
            unit_price_minor=i.unit_price_minor,
            discount_minor=i.discount_minor,
            tax_rate_bps=i.tax_rate_bps,
            tax_minor=i.tax_minor,
            line_total_minor=i.line_total_minor,
            requires_serial=i.requires_serial,
            warranty_months_snapshot=i.warranty_months_snapshot,
            extra_warranty_months_snapshot=i.extra_warranty_months_snapshot,
            return_window_days_snapshot=i.return_window_days_snapshot,
            digital_released_at=i.digital_released_at,
            serials=[
                OrderItemSerialRead(
                    id=s.id,
                    serial_number_id=s.serial_number_id,
                    serial_value=s.serial_number.serial_value,
                    serial_type=s.serial_number.serial_type,
                    assigned_at=s.assigned_at,
                    released_at=s.released_at,
                )
                for s in i.serial_assignments
            ],
        )
        for i in order.items
    ]
    payments_out = [
        PaymentRead(
            id=p.id,
            order_id=p.order_id,
            provider=p.provider,
            provider_reference=p.provider_reference,
            status=p.status,
            amount_minor=p.amount_minor,
            refunded_minor=p.refunded_minor,
            cod_fee_minor=p.cod_fee_minor,
            currency_code=p.currency_code,
            collected_by_user_id=p.collected_by_user_id,
            collected_at=p.collected_at,
            created_at=p.created_at,
            transactions=[PaymentTransactionRead.model_validate(t) for t in p.transactions],
        )
        for p in order.payments
    ]
    return OrderDetailRead(
        id=order.id,
        order_number=order.order_number,
        user_id=order.user_id,
        status=order.status,
        payment_status=order.payment_status,
        payment_provider=order.payment_provider,
        currency_code=order.currency_code,
        tax_inclusive=order.tax_inclusive,
        subtotal_minor=order.subtotal_minor,
        discount_minor=order.discount_minor,
        tax_minor=order.tax_minor,
        shipping_minor=order.shipping_minor,
        cod_fee_minor=order.cod_fee_minor,
        total_minor=order.total_minor,
        coupon_code=order.coupon_code,
        shipping_address_snapshot=order.shipping_address_snapshot,
        billing_address_snapshot=order.billing_address_snapshot,
        shipping_method_snapshot=order.shipping_method_snapshot,
        notes=order.notes,
        cancelled_reason=order.cancelled_reason,
        created_at=order.created_at,
        updated_at=order.updated_at,
        items=items_out,
        payments=payments_out,
        status_history=[OrderStatusHistoryRead.model_validate(h) for h in order.status_history],
    )


def get_order_for_user(
    db: Session,
    order_id: int,
    *,
    user_id: int | None = None,
    allow_any: bool = False,
) -> Order:
    order = db.execute(_order_detail_stmt().where(Order.id == order_id)).scalar_one_or_none()
    if order is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", "Order not found")
    if not allow_any and order.user_id != user_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "FORBIDDEN", "You do not have access to this order")
    return order


def list_orders(
    db: Session,
    *,
    user_id: int | None = None,
    order_status: str | None = None,
    payment_status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[OrderSummaryRead], int]:
    filters = []
    if user_id is not None:
        filters.append(Order.user_id == user_id)
    if order_status:
        filters.append(Order.status == order_status)
    if payment_status:
        filters.append(Order.payment_status == payment_status)

    total = int(db.execute(select(func.count(Order.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(Order)
            .where(*filters)
            .order_by(Order.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return [OrderSummaryRead.model_validate(r) for r in rows], total


# ---------------------------------------------------------------------------
# Idempotent Checkout (Authenticated Users Only)
# ---------------------------------------------------------------------------


def checkout(
    db: Session,
    *,
    user_id: int,
    data: CheckoutRequest,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> tuple[OrderDetailRead, bool]:
    """Place an order from the authenticated user's cart.

    Returns (order_detail, replayed_from_idempotency).
    Commits inventory immediately (never expires after order creation).
    Serials/IMEIs are NOT assigned at checkout—they are assigned by warehouse staff at packing.
    """
    req_hash = idempotency_service.compute_request_hash(
        {"user_id": user_id, **data.model_dump()}
    )
    if idempotency_key:
        cached = idempotency_service.lookup_idempotency(
            db,
            scope="order_create",
            key=idempotency_key,
            request_hash=req_hash,
            user_id=user_id,
        )
        if cached is not None:
            return OrderDetailRead.model_validate(cached.body), True

    # Load user's cart
    cart = db.execute(
        select(Cart)
        .where(Cart.user_id == user_id)
        .options(
            selectinload(Cart.items)
            .selectinload(CartItem.variant)
            .selectinload(ProductVariant.product)
        )
        .with_for_update()
    ).scalar_one_or_none()
    if cart is None or not cart.items:
        raise AppError(status.HTTP_400_BAD_REQUEST, "EMPTY_CART", "Your cart is empty")

    # Validate addresses (strictly owned by user)
    ship_addr = customer_service.get_owned_address(db, user_id, data.shipping_address_id)
    bill_addr = (
        customer_service.get_owned_address(db, user_id, data.billing_address_id)
        if data.billing_address_id
        else ship_addr
    )

    # Validate active variants & compute total physical weight
    total_weight_grams = 0
    quote_inputs: list[pricing_service.QuoteItemInput] = []
    for item in cart.items:
        if not item.variant.is_active or not item.variant.product.is_active:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "VARIANT_NOT_AVAILABLE",
                f"SKU '{item.variant.sku}' is no longer available",
            )
        if item.variant.product.product_type == "physical":
            total_weight_grams += item.variant.weight_grams * item.quantity
        quote_inputs.append(
            pricing_service.QuoteItemInput(variant=item.variant, quantity=item.quantity)
        )

    # Match serviceable shipping zone & selected shipping rate
    matched_zone = shipping_zone_service.match_zone(
        db,
        country_code=ship_addr.country_code,
        state=ship_addr.state,
        postal_code=ship_addr.postal_code,
    )
    if matched_zone is None:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ADDRESS_NOT_SERVICEABLE",
            "Shipping address is outside serviceable delivery zones",
        )

    rate = db.execute(
        select(ShippingRate).where(
            ShippingRate.id == data.shipping_rate_id,
            ShippingRate.zone_id == matched_zone.id,
            ShippingRate.is_active.is_(True),
        )
    ).scalar_one_or_none()
    if rate is None:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SHIPPING_RATE",
            "Selected shipping rate is not available for this delivery zone",
        )

    store = settings_service.get_store_settings(db)
    effective_coupon = data.coupon_code or cart.coupon_code

    # Preliminary quote (before COD fee) to determine subtotal & shipping
    prelim_subtotal = sum(ci.variant.price_minor * ci.quantity for ci in cart.items)
    shipping_minor = shipping_zone_service.compute_rate_price_minor(
        rate,
        order_subtotal_minor=prelim_subtotal,
        total_weight_grams=total_weight_grams,
    )
    prelim_quote = pricing_service.quote_items(
        db,
        lines=quote_inputs,
        country_code=ship_addr.country_code,
        region_code=ship_addr.state,
        postal_code=ship_addr.postal_code,
        coupon_code=effective_coupon,
        shipping_minor=shipping_minor,
        cod_fee_minor=0,
        user_id=user_id,
        strict_coupon=True,
    )

    # Lock customer profile row to serialize concurrent COD-limit checks for this user
    profile = db.execute(
        select(CustomerProfile)
        .where(CustomerProfile.user_id == user_id)
        .with_for_update()
    ).scalar_one_or_none()
    if profile is None:
        profile = CustomerProfile(user_id=user_id)
        db.add(profile)
        db.flush()

    open_unpaid_cod = int(
        db.execute(
            select(func.count(Order.id)).where(
                Order.user_id == user_id,
                Order.payment_provider == "cod",
                Order.payment_status.in_(("unpaid", "pending_cod")),
                Order.status.in_(OPEN_UNPAID_ORDER_STATUSES),
            )
        ).scalar_one()
    )

    provider = get_payment_provider(data.payment_provider)
    cod_fee_minor = provider.validate_eligibility(
        PaymentEligibilityContext(
            order_total_minor=prelim_quote.total_minor,
            currency_code=store.currency_code,
            shipping_postal_code=ship_addr.postal_code,
            cod_zone_supported=matched_zone.cod_supported,
            customer_cod_blocked=profile.cod_blocked,
            open_unpaid_cod_orders=open_unpaid_cod,
            cod_enabled=store.cod_enabled,
            cod_min_order_minor=store.cod_min_order_minor,
            cod_max_order_minor=store.cod_max_order_minor,
            cod_max_open_unpaid_orders=store.cod_max_open_unpaid_orders,
            cod_fee_minor=store.cod_fee_minor,
        )
    )

    # Final authoritative server-side pricing quote including COD fee
    final_quote = pricing_service.quote_items(
        db,
        lines=quote_inputs,
        country_code=ship_addr.country_code,
        region_code=ship_addr.state,
        postal_code=ship_addr.postal_code,
        coupon_code=effective_coupon,
        shipping_minor=shipping_minor,
        cod_fee_minor=cod_fee_minor,
        user_id=user_id,
        strict_coupon=True,
    )

    now = datetime.now(timezone.utc)
    order_number = f"ORD-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"

    # Atomically commit stock (permanent on_hand deduction; never expires!)
    inventory_service.commit_stock_for_order(
        db,
        lines=[(ci.variant_id, ci.quantity) for ci in cart.items],
        order_reference=order_number,
        hold_token=data.hold_token,
        actor_user_id=user_id,
    )

    initial_payment_status = "pending_cod" if provider.name == "cod" else "unpaid"
    order = Order(
        order_number=order_number,
        user_id=user_id,
        status="confirmed",
        payment_status=initial_payment_status,
        payment_provider=provider.name,
        currency_code=final_quote.currency_code,
        tax_inclusive=final_quote.tax_inclusive,
        subtotal_minor=final_quote.subtotal_minor,
        discount_minor=final_quote.discount_minor,
        tax_minor=final_quote.tax_minor,
        shipping_minor=final_quote.shipping_minor,
        cod_fee_minor=final_quote.cod_fee_minor,
        total_minor=final_quote.total_minor,
        coupon_code=final_quote.coupon_code,
        shipping_address_snapshot=_address_snapshot(ship_addr),
        billing_address_snapshot=_address_snapshot(bill_addr),
        shipping_method_snapshot={
            "zone_id": matched_zone.id,
            "zone_name": matched_zone.name,
            "rate_id": rate.id,
            "rate_name": rate.name,
            "carrier_code": rate.carrier_code,
            "min_days": rate.min_days,
            "max_days": rate.max_days,
        },
        notes=data.notes,
    )
    db.add(order)
    db.flush()

    # Create order items (preserving parent -> add-on links!)
    cart_item_to_order_item: dict[int, OrderItem] = {}
    for ci, priced in zip(cart.items, final_quote.lines):
        prod = ci.variant.product
        release_digital = (
            now
            if (prod.product_type == "digital" and store.release_digital_before_payment)
            else None
        )
        oi = OrderItem(
            order_id=order.id,
            vendor_id=prod.vendor_id,
            product_id=prod.id,
            variant_id=ci.variant_id,
            parent_order_item_id=None,
            product_type=prod.product_type,
            service_kind=prod.service_kind,
            sku_snapshot=ci.variant.sku,
            title_snapshot=priced.title,
            quantity=ci.quantity,
            unit_price_minor=priced.unit_price_minor,
            discount_minor=priced.discount_minor,
            tax_rate_bps=priced.tax_rate_bps,
            tax_minor=priced.tax_minor,
            line_total_minor=priced.line_total_minor,
            requires_serial=prod.requires_serial,
            warranty_months_snapshot=prod.warranty_months,
            extra_warranty_months_snapshot=prod.extra_warranty_months,
            return_window_days_snapshot=prod.return_window_days,
            digital_delivery_meta_snapshot=prod.digital_delivery_meta,
            digital_released_at=release_digital,
        )
        db.add(oi)
        db.flush()
        cart_item_to_order_item[ci.id] = oi

    for ci in cart.items:
        if ci.parent_cart_item_id and ci.parent_cart_item_id in cart_item_to_order_item:
            cart_item_to_order_item[ci.id].parent_order_item_id = cart_item_to_order_item[
                ci.parent_cart_item_id
            ].id

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=None,
            to_status="confirmed",
            actor_user_id=user_id,
            note="Order placed",
        )
    )

    if final_quote.coupon_code:
        pricing_service.record_coupon_redemption(
            db,
            coupon_code=final_quote.coupon_code,
            user_id=user_id,
            order_id=order.id,
            discount_minor=final_quote.discount_minor,
        )

    # Initiate payment record through provider interface
    init_result = provider.initiate(
        order_number=order.order_number,
        amount_minor=order.total_minor,
        currency_code=order.currency_code,
    )
    payment = Payment(
        order_id=order.id,
        provider=provider.name,
        provider_reference=init_result.provider_reference,
        status=init_result.status,
        amount_minor=order.total_minor,
        cod_fee_minor=order.cod_fee_minor,
        currency_code=order.currency_code,
        metadata_json=init_result.metadata,
    )
    db.add(payment)
    db.flush()
    db.add(
        PaymentTransaction(
            payment_id=payment.id,
            order_id=order.id,
            tx_type="initiate",
            amount_minor=order.total_minor,
            status="succeeded",
            reference=init_result.provider_reference,
            actor_user_id=user_id,
        )
    )

    # Clear cart
    cart_service.clear_cart(db, cart)

    audit_service.record_audit(
        db,
        actor_user_id=user_id,
        action="order.create",
        resource_type="order",
        resource_id=order.id,
        after={
            "order_number": order.order_number,
            "total_minor": order.total_minor,
            "payment_provider": order.payment_provider,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    emit_event(
        db,
        "order.created",
        {
            "order_id": order.id,
            "order_number": order.order_number,
            "user_id": user_id,
            "total_minor": order.total_minor,
            "currency_code": order.currency_code,
        },
    )

    db.flush()
    loaded = db.execute(_order_detail_stmt().where(Order.id == order.id)).scalar_one()
    detail = serialize_order_detail(loaded)

    if idempotency_key:
        idempotency_service.save_idempotency(
            db,
            scope="order_create",
            key=idempotency_key,
            request_hash=req_hash,
            response_status=status.HTTP_201_CREATED,
            response_body=detail.model_dump(mode="json"),
            user_id=user_id,
        )

    db.commit()
    return detail, False


# ---------------------------------------------------------------------------
# Packing & Serial/IMEI Assignment (Warehouse Staff)
# ---------------------------------------------------------------------------


def assign_serials_to_order_item(
    db: Session,
    *,
    order_id: int,
    item_id: int,
    data: AssignSerialsRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> OrderDetailRead:
    """Assign physical serial numbers / IMEIs to an order item while packing."""
    order = db.execute(
        select(Order).where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", "Order not found")
    if order.status not in {"confirmed", "processing"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ORDER_STATE",
            f"Serials can only be assigned while order is confirmed or processing (current: '{order.status}')",
        )

    item = db.execute(
        select(OrderItem)
        .where(OrderItem.id == item_id, OrderItem.order_id == order_id)
        .options(selectinload(OrderItem.serial_assignments))
    ).scalar_one_or_none()
    if item is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_ITEM_NOT_FOUND", "Order item not found")
    if not item.requires_serial:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "SERIAL_NOT_REQUIRED",
            "This order item does not require serial/IMEI tracking",
        )

    normalized = [inventory_service.normalize_serial(v) for v in data.serial_values]
    if len(normalized) != len(set(normalized)):
        raise AppError(
            status.HTTP_409_CONFLICT,
            "DUPLICATE_SERIAL_IN_REQUEST",
            "Duplicate serial/IMEI in request",
        )

    active_assigned = [s for s in item.serial_assignments if s.released_at is None]
    if len(active_assigned) + len(normalized) > item.quantity:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "TOO_MANY_SERIALS",
            f"Item requires {item.quantity} serial(s); already assigned {len(active_assigned)}",
        )

    # Lock serial rows in deterministic order to prevent concurrent double-assignment
    serial_rows = list(
        db.execute(
            select(SerialNumber)
            .where(SerialNumber.serial_value.in_(normalized))
            .order_by(SerialNumber.id.asc())
            .with_for_update()
        ).scalars()
    )
    by_val = {s.serial_value: s for s in serial_rows}
    missing = [v for v in normalized if v not in by_val]
    if missing:
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "SERIAL_NOT_FOUND",
            f"Serial/IMEI not found: {', '.join(missing)}",
        )

    for val in normalized:
        sn = by_val[val]
        if sn.variant_id != item.variant_id:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "SERIAL_VARIANT_MISMATCH",
                f"Serial '{sn.serial_value}' does not belong to SKU '{item.sku_snapshot}'",
            )
        if sn.status != "in_stock":
            raise AppError(
                status.HTTP_409_CONFLICT,
                "SERIAL_NOT_AVAILABLE",
                f"Serial '{sn.serial_value}' is not in_stock (current status: '{sn.status}')",
            )
        # Double-check no active assignment exists (also enforced by partial unique index)
        existing_active = db.execute(
            select(OrderItemSerial.id).where(
                OrderItemSerial.serial_number_id == sn.id,
                OrderItemSerial.released_at.is_(None),
            )
        ).first()
        if existing_active is not None:
            raise AppError(
                status.HTTP_409_CONFLICT,
                "SERIAL_ALREADY_ASSIGNED",
                f"Serial '{sn.serial_value}' is already assigned to an active order",
            )

        sn.status = "allocated"
        db.add(
            OrderItemSerial(
                order_item_id=item.id,
                serial_number_id=sn.id,
                assigned_by_user_id=actor_user_id,
            )
        )

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="order.assign_serials",
        resource_type="order",
        resource_id=order.id,
        after={"order_item_id": item.id, "serials": normalized},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    loaded = db.execute(_order_detail_stmt().where(Order.id == order.id)).scalar_one()
    return serialize_order_detail(loaded)


def _release_order_serials(
    db: Session, order: Order, *, target_serial_status: str = "in_stock"
) -> None:
    now = datetime.now(timezone.utc)
    for item in order.items:
        for assign in item.serial_assignments:
            if assign.released_at is None:
                assign.released_at = now
                sn = db.execute(
                    select(SerialNumber)
                    .where(SerialNumber.id == assign.serial_number_id)
                    .with_for_update()
                ).scalar_one()
                sn.status = target_serial_status


# ---------------------------------------------------------------------------
# Order Status Lifecycle & Cancellation
# ---------------------------------------------------------------------------


def update_order_status(
    db: Session,
    *,
    order_id: int,
    data: OrderStatusUpdateRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> OrderDetailRead:
    order = db.execute(
        _order_detail_stmt().where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", "Order not found")

    if data.status == order.status:
        return serialize_order_detail(order)

    allowed = ALLOWED_TRANSITIONS.get(order.status, set())
    if data.status not in allowed:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_STATUS_TRANSITION",
            f"Cannot transition order from '{order.status}' to '{data.status}'",
        )

    # Enforce serial/IMEI assignment before packing!
    if data.status == "packed":
        missing_items = []
        for item in order.items:
            if item.requires_serial:
                active_count = sum(1 for s in item.serial_assignments if s.released_at is None)
                if active_count != item.quantity:
                    missing_items.append(
                        f"{item.sku_snapshot} ({active_count}/{item.quantity})"
                    )
        if missing_items:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "SERIALS_REQUIRED_BEFORE_PACK",
                f"Assign serial/IMEI numbers before packing: {', '.join(missing_items)}",
            )

    prev = order.status
    order.status = data.status

    # Propagate serial lifecycle status
    if data.status == "shipped":
        for item in order.items:
            for assign in item.serial_assignments:
                if assign.released_at is None:
                    assign.serial_number.status = "shipped"
    elif data.status == "delivered":
        for item in order.items:
            for assign in item.serial_assignments:
                if assign.released_at is None:
                    assign.serial_number.status = "delivered"
        from app.services import warranty_service

        warranty_service.activate_warranties_for_order(db, order)
    elif data.status in {"cancelled", "refused"}:
        _handle_order_abort(
            db,
            order=order,
            reason_code="refused_delivery" if data.status == "refused" else "cancellation",
            note=data.note or f"Order {data.status}",
            actor_user_id=actor_user_id,
        )

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=prev,
            to_status=data.status,
            actor_user_id=actor_user_id,
            note=data.note,
        )
    )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="order.status_update",
        resource_type="order",
        resource_id=order.id,
        before={"status": prev},
        after={"status": data.status, "note": data.note},
        ip_address=ip_address,
        request_id=request_id,
    )
    emit_event(
        db,
        f"order.{data.status}",
        {
            "order_id": order.id,
            "order_number": order.order_number,
            "user_id": order.user_id,
            "from_status": prev,
            "to_status": data.status,
        },
    )

    db.commit()
    loaded = db.execute(_order_detail_stmt().where(Order.id == order.id)).scalar_one()
    return serialize_order_detail(loaded)


def _handle_order_abort(
    db: Session,
    *,
    order: Order,
    reason_code: str,
    note: str,
    actor_user_id: int,
) -> None:
    """Restore committed stock, release assigned serials, and void unpaid COD payment."""
    physical_lines = [
        (i.variant_id, i.quantity) for i in order.items if i.product_type == "physical"
    ]
    if physical_lines:
        inventory_service.restore_stock(
            db,
            lines=physical_lines,
            reason=reason_code,
            reference_type="order",
            reference_id=order.order_number,
            actor_user_id=actor_user_id,
            note=note,
        )
    _release_order_serials(db, order, target_serial_status="in_stock")

    # Void pending COD payment if not yet collected
    for payment in order.payments:
        if payment.status == "pending":
            provider = get_payment_provider(payment.provider)
            provider.void(provider_reference=payment.provider_reference, reason=note)
            payment.status = "voided"
            db.add(
                PaymentTransaction(
                    payment_id=payment.id,
                    order_id=order.id,
                    tx_type="void",
                    amount_minor=payment.amount_minor,
                    status="succeeded",
                    reference=payment.provider_reference,
                    reason=note,
                    actor_user_id=actor_user_id,
                )
            )
            order.payment_status = "voided"


def cancel_order(
    db: Session,
    *,
    order_id: int,
    data: OrderCancelRequest,
    actor_user_id: int,
    is_admin: bool = False,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> OrderDetailRead:
    order = db.execute(
        _order_detail_stmt().where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", "Order not found")
    if not is_admin and order.user_id != actor_user_id:
        raise AppError(status.HTTP_403_FORBIDDEN, "FORBIDDEN", "You cannot cancel this order")
    if order.status not in {"pending", "confirmed", "processing", "packed"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ORDER_CANNOT_BE_CANCELLED",
            f"Order in status '{order.status}' cannot be cancelled",
        )

    prev = order.status
    order.status = "cancelled"
    order.cancelled_reason = data.reason
    _handle_order_abort(
        db,
        order=order,
        reason_code="cancellation",
        note=data.reason,
        actor_user_id=actor_user_id,
    )
    db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=prev,
            to_status="cancelled",
            actor_user_id=actor_user_id,
            note=data.reason,
        )
    )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="order.cancel",
        resource_type="order",
        resource_id=order.id,
        before={"status": prev},
        after={"status": "cancelled", "reason": data.reason},
        ip_address=ip_address,
        request_id=request_id,
    )
    emit_event(
        db,
        "order.cancelled",
        {"order_id": order.id, "order_number": order.order_number, "user_id": order.user_id},
    )
    db.commit()
    loaded = db.execute(_order_detail_stmt().where(Order.id == order.id)).scalar_one()
    return serialize_order_detail(loaded)


# ---------------------------------------------------------------------------
# COD Cash Collection & Manual Refunds (Idempotent)
# ---------------------------------------------------------------------------


def collect_cod_payment(
    db: Session,
    *,
    payment_id: int,
    data: CollectCodRequest,
    actor_user_id: int,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> PaymentRead:
    req_hash = idempotency_service.compute_request_hash(
        {"payment_id": payment_id, **data.model_dump()}
    )
    if idempotency_key:
        cached = idempotency_service.lookup_idempotency(
            db,
            scope="payment_collect_cod",
            key=idempotency_key,
            request_hash=req_hash,
            user_id=actor_user_id,
        )
        if cached is not None:
            return PaymentRead.model_validate(cached.body)

    payment = db.execute(
        select(Payment)
        .where(Payment.id == payment_id)
        .options(selectinload(Payment.transactions))
        .with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PAYMENT_NOT_FOUND", "Payment not found")

    order = db.execute(
        select(Order)
        .where(Order.id == payment.order_id)
        .options(selectinload(Order.items))
        .with_for_update()
    ).scalar_one()

    if order.status in {"cancelled", "refused"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ORDER_ABORTED",
            f"Cannot collect COD on a '{order.status}' order",
        )

    # Idempotent if already captured
    if payment.status == "captured":
        return PaymentRead.model_validate(payment)

    if payment.status != "pending":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PAYMENT_STATE",
            f"Cannot collect cash when payment status is '{payment.status}'",
        )

    collected_amount = data.amount_minor or payment.amount_minor
    if collected_amount != payment.amount_minor:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "COD_AMOUNT_MISMATCH",
            f"Expected exact COD amount {payment.amount_minor} minor units",
        )

    provider = get_payment_provider(payment.provider)
    res = provider.capture(
        provider_reference=payment.provider_reference,
        amount_minor=collected_amount,
        currency_code=payment.currency_code,
        metadata={"note": data.note},
    )

    now = datetime.now(timezone.utc)
    payment.status = res.status
    payment.collected_by_user_id = actor_user_id
    payment.collected_at = now
    order.payment_status = "paid"

    # Unlock any digital items on the order now that payment is settled
    for item in order.items:
        if item.product_type == "digital" and item.digital_released_at is None:
            item.digital_released_at = now

    db.add(
        PaymentTransaction(
            payment_id=payment.id,
            order_id=order.id,
            tx_type="cod_collection",
            amount_minor=collected_amount,
            status="succeeded",
            reference=data.reference or payment.provider_reference,
            reason=data.note,
            actor_user_id=actor_user_id,
        )
    )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="payment.cod_collected",
        resource_type="payment",
        resource_id=payment.id,
        after={"order_id": order.id, "amount_minor": collected_amount, "status": payment.status},
        ip_address=ip_address,
        request_id=request_id,
    )
    emit_event(
        db,
        "payment.collected",
        {
            "payment_id": payment.id,
            "order_id": order.id,
            "order_number": order.order_number,
            "user_id": order.user_id,
            "amount_minor": collected_amount,
        },
    )
    db.flush()

    loaded = db.execute(
        select(Payment)
        .where(Payment.id == payment.id)
        .options(selectinload(Payment.transactions))
        .execution_options(populate_existing=True)
    ).scalar_one()
    out = PaymentRead.model_validate(loaded)

    if idempotency_key:
        idempotency_service.save_idempotency(
            db,
            scope="payment_collect_cod",
            key=idempotency_key,
            request_hash=req_hash,
            response_status=status.HTTP_200_OK,
            response_body=out.model_dump(mode="json"),
            user_id=actor_user_id,
        )

    db.commit()
    return out


def record_manual_refund(
    db: Session,
    *,
    payment_id: int,
    data: ManualRefundRequest,
    actor_user_id: int,
    idempotency_key: str | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> PaymentRead:
    req_hash = idempotency_service.compute_request_hash(
        {"payment_id": payment_id, **data.model_dump()}
    )
    if idempotency_key:
        cached = idempotency_service.lookup_idempotency(
            db,
            scope="payment_refund",
            key=idempotency_key,
            request_hash=req_hash,
            user_id=actor_user_id,
        )
        if cached is not None:
            return PaymentRead.model_validate(cached.body)

    payment = db.execute(
        select(Payment)
        .where(Payment.id == payment_id)
        .options(selectinload(Payment.transactions))
        .with_for_update()
    ).scalar_one_or_none()
    if payment is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PAYMENT_NOT_FOUND", "Payment not found")

    if payment.status not in {"captured", "partially_refunded"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "PAYMENT_NOT_REFUNDABLE",
            f"Cannot refund payment in status '{payment.status}'",
        )

    remaining = payment.amount_minor - payment.refunded_minor
    if data.amount_minor > remaining:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "REFUND_EXCEEDS_REMAINING",
            f"Refund amount ({data.amount_minor}) exceeds remaining refundable balance ({remaining})",
        )

    order = db.execute(
        select(Order).where(Order.id == payment.order_id).with_for_update()
    ).scalar_one()

    provider = get_payment_provider(payment.provider)
    res = provider.refund(
        provider_reference=payment.provider_reference,
        amount_minor=data.amount_minor,
        currency_code=payment.currency_code,
        reason=data.reason,
    )

    payment.refunded_minor += data.amount_minor
    if payment.refunded_minor >= payment.amount_minor:
        payment.status = "refunded"
        order.payment_status = "refunded"
    else:
        payment.status = "partially_refunded"
        order.payment_status = "partially_refunded"

    db.add(
        PaymentTransaction(
            payment_id=payment.id,
            order_id=order.id,
            return_id=data.return_id,
            tx_type="manual_refund" if payment.provider == "cod" else "gateway_refund",
            amount_minor=data.amount_minor,
            status="succeeded",
            reference=data.reference or res.provider_reference,
            reason=data.reason,
            actor_user_id=actor_user_id,
        )
    )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="payment.refund",
        resource_type="payment",
        resource_id=payment.id,
        after={
            "order_id": order.id,
            "refund_minor": data.amount_minor,
            "total_refunded_minor": payment.refunded_minor,
            "status": payment.status,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    emit_event(
        db,
        "payment.refunded",
        {
            "payment_id": payment.id,
            "order_id": order.id,
            "order_number": order.order_number,
            "user_id": order.user_id,
            "amount_minor": data.amount_minor,
        },
    )
    db.flush()

    loaded = db.execute(
        select(Payment)
        .where(Payment.id == payment.id)
        .options(selectinload(Payment.transactions))
        .execution_options(populate_existing=True)
    ).scalar_one()
    out = PaymentRead.model_validate(loaded)

    if idempotency_key:
        idempotency_service.save_idempotency(
            db,
            scope="payment_refund",
            key=idempotency_key,
            request_hash=req_hash,
            response_status=status.HTTP_200_OK,
            response_body=out.model_dump(mode="json"),
            user_id=actor_user_id,
        )

    db.commit()
    return out


# ---------------------------------------------------------------------------
# Digital Goods Delivery Gate
# ---------------------------------------------------------------------------


def get_digital_goods_for_order(
    db: Session,
    *,
    order_id: int,
    user_id: int,
    allow_any: bool = False,
) -> list[DigitalGoodsItemRead]:
    order = get_order_for_user(db, order_id, user_id=user_id, allow_any=allow_any)
    digital_items = [i for i in order.items if i.product_type == "digital"]
    if not digital_items:
        return []
    unreleased = [i for i in digital_items if i.digital_released_at is None]
    if unreleased:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "DIGITAL_GOODS_PAYMENT_REQUIRED",
            "Digital goods are released only after payment is confirmed",
        )
    return [
        DigitalGoodsItemRead(
            order_item_id=i.id,
            sku=i.sku_snapshot,
            title=i.title_snapshot,
            released_at=i.digital_released_at,  # type: ignore[arg-type]
            delivery_meta=i.digital_delivery_meta_snapshot,
        )
        for i in digital_items
    ]
