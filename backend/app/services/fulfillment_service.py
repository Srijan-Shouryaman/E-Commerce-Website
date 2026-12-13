from __future__ import annotations

from datetime import datetime, timezone
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.adapters.shipping import get_shipping_provider
from app.core.errors import AppError
from app.models.fulfillment import ReturnItem, ReturnRequest, Shipment
from app.models.inventory import SerialNumber
from app.models.order import Order, OrderItem, OrderItemSerial, OrderStatusHistory
from app.models.payment import Payment
from app.schemas.fulfillment import (
    ReturnCompleteRequest,
    ReturnCreateRequest,
    ReturnDecisionRequest,
    ReturnInspectRequest,
    ReturnItemRead,
    ReturnRead,
    ShipmentCreateRequest,
    ShipmentStatusUpdateRequest,
)
from app.schemas.order import ManualRefundRequest
from app.services import audit_service, inventory_service, order_service, warranty_service


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------
# Shipments, Tracking & Refused Delivery Handling
# ---------------------------------------------------------------------------


def create_shipment(
    db: Session,
    *,
    order_id: int,
    data: ShipmentCreateRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Shipment:
    order = db.execute(
        order_service._order_detail_stmt().where(Order.id == order_id).with_for_update()
    ).scalar_one_or_none()
    if order is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ORDER_NOT_FOUND", "Order not found")
    if order.status != "packed":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ORDER_NOT_PACKED",
            f"Order must be 'packed' (with serials assigned) before shipping (current: '{order.status}')",
        )

    carrier_code = data.carrier_code or order.shipping_method_snapshot.get("carrier_code", "standard")
    if data.tracking_number:
        tracking_number = data.tracking_number.strip()
        if (
            db.execute(
                select(Shipment.id).where(Shipment.tracking_number == tracking_number)
            ).first()
            is not None
        ):
            raise AppError(
                status.HTTP_409_CONFLICT, "TRACKING_EXISTS", "Tracking number already exists"
            )
    else:
        provider = get_shipping_provider(carrier_code)
        cod_amt = order.total_minor if order.payment_status == "pending_cod" else 0
        dispatch = provider.create_shipment(
            order_number=order.order_number,
            destination=order.shipping_address_snapshot,
            weight_grams=0,
            cod_amount_minor=cod_amt,
        )
        tracking_number = dispatch.tracking_number

    now = datetime.now(timezone.utc)
    shipment = Shipment(
        order_id=order.id,
        carrier_code=carrier_code,
        tracking_number=tracking_number,
        status="shipped",
        shipped_at=now,
        events_json=[
            {
                "status": "shipped",
                "timestamp": now.isoformat(),
                "note": data.note or "Shipment dispatched from warehouse",
            }
        ],
    )
    db.add(shipment)

    prev = order.status
    order.status = "shipped"
    for item in order.items:
        for assign in item.serial_assignments:
            if assign.released_at is None:
                assign.serial_number.status = "shipped"

    db.add(
        OrderStatusHistory(
            order_id=order.id,
            from_status=prev,
            to_status="shipped",
            actor_user_id=actor_user_id,
            note=f"Shipped via {carrier_code} ({tracking_number})",
        )
    )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="shipment.create",
        resource_type="shipment",
        resource_id=tracking_number,
        after={"order_id": order.id, "carrier_code": carrier_code, "tracking_number": tracking_number},
        ip_address=ip_address,
        request_id=request_id,
    )
    order_service.emit_event(
        db,
        "shipping.shipped",
        {
            "order_id": order.id,
            "order_number": order.order_number,
            "user_id": order.user_id,
            "tracking_number": tracking_number,
            "carrier_code": carrier_code,
        },
    )
    db.commit()
    db.refresh(shipment)
    return shipment


def list_order_shipments(
    db: Session,
    *,
    order_id: int,
    user_id: int,
    allow_any: bool = False,
) -> list[Shipment]:
    order_service.get_order_for_user(db, order_id, user_id=user_id, allow_any=allow_any)
    return list(
        db.execute(
            select(Shipment).where(Shipment.order_id == order_id).order_by(Shipment.id.desc())
        ).scalars()
    )


def update_shipment_status(
    db: Session,
    *,
    shipment_id: int,
    data: ShipmentStatusUpdateRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Shipment:
    shipment = db.execute(
        select(Shipment).where(Shipment.id == shipment_id).with_for_update()
    ).scalar_one_or_none()
    if shipment is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "SHIPMENT_NOT_FOUND", "Shipment not found")

    order = db.execute(
        order_service._order_detail_stmt().where(Order.id == shipment.order_id).with_for_update()
    ).scalar_one()

    now = datetime.now(timezone.utc)
    prev_ship_status = shipment.status
    shipment.status = data.status

    events = list(shipment.events_json or [])
    events.append(
        {
            "status": data.status,
            "timestamp": now.isoformat(),
            "location": data.location,
            "note": data.note or data.refusal_reason,
        }
    )
    shipment.events_json = events

    prev_order_status = order.status
    if data.status == "out_for_delivery" and order.status == "shipped":
        order.status = "out_for_delivery"
        db.add(
            OrderStatusHistory(
                order_id=order.id,
                from_status=prev_order_status,
                to_status="out_for_delivery",
                actor_user_id=actor_user_id,
                note=data.note,
            )
        )
    elif data.status == "delivered":
        shipment.delivered_at = now
        if order.status != "delivered":
            order.status = "delivered"
            for item in order.items:
                for assign in item.serial_assignments:
                    if assign.released_at is None:
                        assign.serial_number.status = "delivered"
            db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    from_status=prev_order_status,
                    to_status="delivered",
                    actor_user_id=actor_user_id,
                    note=data.note or "Delivered to customer",
                )
            )
        # Activate warranties upon delivery!
        warranty_service.activate_warranties_for_order(db, order, delivered_at=now)
        order_service.emit_event(
            db,
            "shipping.delivered",
            {
                "order_id": order.id,
                "order_number": order.order_number,
                "user_id": order.user_id,
                "tracking_number": shipment.tracking_number,
            },
        )
    elif data.status == "refused":
        shipment.refused_at = now
        shipment.refusal_reason = data.refusal_reason or data.note or "Customer refused delivery"
        if order.status != "refused":
            order.status = "refused"
            order_service._handle_order_abort(
                db,
                order=order,
                reason_code="refused_delivery",
                note=shipment.refusal_reason,
                actor_user_id=actor_user_id,
            )
            db.add(
                OrderStatusHistory(
                    order_id=order.id,
                    from_status=prev_order_status,
                    to_status="refused",
                    actor_user_id=actor_user_id,
                    note=shipment.refusal_reason,
                )
            )
        order_service.emit_event(
            db,
            "shipping.refused",
            {
                "order_id": order.id,
                "order_number": order.order_number,
                "user_id": order.user_id,
                "reason": shipment.refusal_reason,
            },
        )

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="shipment.status_update",
        resource_type="shipment",
        resource_id=shipment.id,
        before={"status": prev_ship_status},
        after={"status": shipment.status, "order_status": order.status},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(shipment)
    return shipment


# ---------------------------------------------------------------------------
# Returns & Replacements (Return Window + Serial Verification + Condition)
# ---------------------------------------------------------------------------


def _return_stmt():
    return (
        select(ReturnRequest)
        .options(
            selectinload(ReturnRequest.items).selectinload(ReturnItem.serial_number),
            selectinload(ReturnRequest.items).selectinload(ReturnItem.order_item),
        )
        .execution_options(populate_existing=True)
    )


def _serialize_return(ret: ReturnRequest) -> ReturnRead:
    return ReturnRead(
        id=ret.id,
        return_number=ret.return_number,
        order_id=ret.order_id,
        user_id=ret.user_id,
        return_type=ret.return_type,
        status=ret.status,
        reason=ret.reason,
        refund_amount_minor=ret.refund_amount_minor,
        replacement_order_id=ret.replacement_order_id,
        admin_notes=ret.admin_notes,
        created_at=ret.created_at,
        updated_at=ret.updated_at,
        items=[
            ReturnItemRead(
                id=i.id,
                order_item_id=i.order_item_id,
                serial_number_id=i.serial_number_id,
                serial_value=i.serial_number.serial_value if i.serial_number else None,
                quantity=i.quantity,
                reported_condition=i.reported_condition,
                inspected_condition=i.inspected_condition,
                restock_decision=i.restock_decision,
            )
            for i in ret.items
        ],
    )


def _get_order_delivered_at(db: Session, order: Order) -> datetime | None:
    ship_del = db.execute(
        select(Shipment.delivered_at)
        .where(Shipment.order_id == order.id, Shipment.delivered_at.is_not(None))
        .order_by(Shipment.delivered_at.desc())
    ).scalar_one_or_none()
    if ship_del is not None:
        return _aware(ship_del)
    hist_del = db.execute(
        select(OrderStatusHistory.created_at)
        .where(
            OrderStatusHistory.order_id == order.id,
            OrderStatusHistory.to_status == "delivered",
        )
        .order_by(OrderStatusHistory.created_at.desc())
    ).scalar_one_or_none()
    return _aware(hist_del) if hist_del is not None else None


def request_return(
    db: Session,
    *,
    user_id: int,
    data: ReturnCreateRequest,
) -> ReturnRead:
    order = order_service.get_order_for_user(db, data.order_id, user_id=user_id, allow_any=False)
    if order.status != "delivered":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ORDER_NOT_DELIVERED",
            "Returns can only be requested for delivered orders",
        )

    delivered_at = _get_order_delivered_at(db, order) or _aware(order.updated_at)
    now = datetime.now(timezone.utc)
    days_since_delivery = (now - delivered_at).days

    items_by_id = {i.id: i for i in order.items}
    refund_total = 0
    return_items_to_add: list[ReturnItem] = []

    for req_item in data.items:
        oi = items_by_id.get(req_item.order_item_id)
        if oi is None:
            raise AppError(
                status.HTTP_404_NOT_FOUND,
                "ORDER_ITEM_NOT_FOUND",
                f"Order item {req_item.order_item_id} does not belong to order {order.id}",
            )
        if oi.return_window_days_snapshot <= 0:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "ITEM_NOT_RETURNABLE",
                f"Item '{oi.title_snapshot}' is not returnable",
            )
        if days_since_delivery > oi.return_window_days_snapshot:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "RETURN_WINDOW_EXPIRED",
                f"Return window of {oi.return_window_days_snapshot} days has expired for '{oi.sku_snapshot}'",
            )
        if req_item.quantity > oi.quantity:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_RETURN_QUANTITY",
                f"Requested return quantity exceeds ordered quantity ({oi.quantity})",
            )

        serial_id: int | None = None
        if oi.requires_serial:
            if not req_item.serial_value:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "SERIAL_REQUIRED_FOR_RETURN",
                    f"Serial/IMEI number is required to return '{oi.sku_snapshot}'",
                )
            if req_item.quantity != 1:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "SERIAL_RETURN_ONE_PER_LINE",
                    "Specify one return line per serial/IMEI number (quantity=1)",
                )
            norm = inventory_service.normalize_serial(req_item.serial_value)
            matched = next(
                (
                    s
                    for s in oi.serial_assignments
                    if s.released_at is None and s.serial_number.serial_value == norm
                ),
                None,
            )
            if matched is None:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "SERIAL_NOT_ON_ORDER_ITEM",
                    f"Serial/IMEI '{norm}' was not assigned to this order item",
                )
            serial_id = matched.serial_number_id

            # Ensure this serial is not already in another active return
            dup_ret = db.execute(
                select(ReturnItem.id)
                .join(ReturnRequest, ReturnRequest.id == ReturnItem.return_id)
                .where(
                    ReturnItem.serial_number_id == serial_id,
                    ReturnRequest.status.notin_(("rejected",)),
                )
            ).first()
            if dup_ret is not None:
                raise AppError(
                    status.HTTP_409_CONFLICT,
                    "SERIAL_ALREADY_IN_RETURN",
                    f"A return already exists for serial '{norm}'",
                )

        # Proportional server-side refund calculation in integer minor units
        item_refund = (oi.line_total_minor * req_item.quantity) // oi.quantity
        refund_total += item_refund

        return_items_to_add.append(
            ReturnItem(
                order_item_id=oi.id,
                serial_number_id=serial_id,
                quantity=req_item.quantity,
                reported_condition=req_item.reported_condition,
            )
        )

    ret = ReturnRequest(
        return_number=f"RET-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}",
        order_id=order.id,
        user_id=user_id,
        return_type=data.return_type,
        status="requested",
        reason=data.reason.strip(),
        refund_amount_minor=refund_total if data.return_type == "refund" else 0,
        items=return_items_to_add,
    )
    db.add(ret)
    db.flush()
    order_service.emit_event(
        db,
        "return.requested",
        {
            "return_id": ret.id,
            "return_number": ret.return_number,
            "order_id": order.id,
            "user_id": user_id,
        },
    )
    db.commit()
    loaded = db.execute(_return_stmt().where(ReturnRequest.id == ret.id)).scalar_one()
    return _serialize_return(loaded)


def list_returns(
    db: Session,
    *,
    user_id: int | None = None,
    return_status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[ReturnRead], int]:
    filters = []
    if user_id is not None:
        filters.append(ReturnRequest.user_id == user_id)
    if return_status:
        filters.append(ReturnRequest.status == return_status)
    total = int(db.execute(select(func.count(ReturnRequest.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            _return_stmt()
            .where(*filters)
            .order_by(ReturnRequest.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return [_serialize_return(r) for r in rows], total


def decide_return(
    db: Session,
    *,
    return_id: int,
    data: ReturnDecisionRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ReturnRead:
    ret = db.execute(
        _return_stmt().where(ReturnRequest.id == return_id).with_for_update()
    ).scalar_one_or_none()
    if ret is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "RETURN_NOT_FOUND", "Return request not found")
    if ret.status != "requested":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_RETURN_STATE",
            f"Return in status '{ret.status}' cannot be approved/rejected",
        )
    ret.status = "approved" if data.approve else "rejected"
    if data.admin_notes is not None:
        ret.admin_notes = data.admin_notes

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="return.decide",
        resource_type="return_request",
        resource_id=ret.id,
        after={"status": ret.status, "admin_notes": ret.admin_notes},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    loaded = db.execute(_return_stmt().where(ReturnRequest.id == ret.id)).scalar_one()
    return _serialize_return(loaded)


def inspect_return(
    db: Session,
    *,
    return_id: int,
    data: ReturnInspectRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ReturnRead:
    """Warehouse receives returned items, verifies condition, updates serials & stock."""
    ret = db.execute(
        _return_stmt().where(ReturnRequest.id == return_id).with_for_update()
    ).scalar_one_or_none()
    if ret is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "RETURN_NOT_FOUND", "Return request not found")
    if ret.status not in {"approved", "received"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_RETURN_STATE",
            f"Return must be 'approved' before inspection (current: '{ret.status}')",
        )

    items_by_id = {i.id: i for i in ret.items}
    now = datetime.now(timezone.utc)

    for insp in data.items:
        ri = items_by_id.get(insp.return_item_id)
        if ri is None:
            raise AppError(
                status.HTTP_404_NOT_FOUND,
                "RETURN_ITEM_NOT_FOUND",
                f"Return item {insp.return_item_id} not found",
            )
        ri.inspected_condition = insp.inspected_condition
        decision = insp.restock_decision
        if decision is None:
            decision = "restock" if insp.inspected_condition == "unopened" else (
                "mark_defective" if insp.inspected_condition == "defective" else "restock"
            )
        ri.restock_decision = decision

        # Release active order_item_serial assignment & update serial status
        if ri.serial_number_id is not None:
            assign = db.execute(
                select(OrderItemSerial).where(
                    OrderItemSerial.order_item_id == ri.order_item_id,
                    OrderItemSerial.serial_number_id == ri.serial_number_id,
                    OrderItemSerial.released_at.is_(None),
                )
            ).scalar_one_or_none()
            if assign is not None:
                assign.released_at = now

            sn = db.execute(
                select(SerialNumber)
                .where(SerialNumber.id == ri.serial_number_id)
                .with_for_update()
            ).scalar_one()
            if decision == "restock":
                sn.status = "in_stock"
            elif decision == "scrap":
                sn.status = "scrapped"
            else:
                sn.status = "defective"

        # Restore stock only when decision is `restock`
        if decision == "restock" and ri.order_item.product_type == "physical":
            inventory_service.restore_stock(
                db,
                lines=[(ri.order_item.variant_id, ri.quantity)],
                reason="return_restock",
                reference_type="return",
                reference_id=ret.return_number,
                actor_user_id=actor_user_id,
                note=f"Inspected as {insp.inspected_condition}; restocked",
            )

        # Void active warranty on returned unit
        warranty_service.void_warranties_for_return(
            db, order_item_id=ri.order_item_id, serial_number_id=ri.serial_number_id
        )

    ret.status = "inspected"
    if data.admin_notes is not None:
        ret.admin_notes = data.admin_notes

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="return.inspect",
        resource_type="return_request",
        resource_id=ret.id,
        after={"status": ret.status},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    loaded = db.execute(_return_stmt().where(ReturnRequest.id == ret.id)).scalar_one()
    return _serialize_return(loaded)


def complete_return(
    db: Session,
    *,
    return_id: int,
    data: ReturnCompleteRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ReturnRead:
    """Finalize return: issue manual refund OR create a replacement order."""
    ret = db.execute(
        _return_stmt().where(ReturnRequest.id == return_id).with_for_update()
    ).scalar_one_or_none()
    if ret is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "RETURN_NOT_FOUND", "Return request not found")
    if ret.status != "inspected":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_RETURN_STATE",
            f"Return must be 'inspected' before completion (current: '{ret.status}')",
        )

    orig_order = db.execute(
        order_service._order_detail_stmt().where(Order.id == ret.order_id).with_for_update()
    ).scalar_one()

    if ret.return_type == "refund" and data.issue_refund and ret.refund_amount_minor > 0:
        payment = db.execute(
            select(Payment)
            .where(
                Payment.order_id == orig_order.id,
                Payment.status.in_(("captured", "partially_refunded")),
            )
            .order_by(Payment.id.asc())
        ).scalar_one_or_none()
        if payment is not None:
            order_service.record_manual_refund(
                db,
                payment_id=payment.id,
                data=ManualRefundRequest(
                    amount_minor=ret.refund_amount_minor,
                    reason=f"Return {ret.return_number}: {ret.reason}",
                    reference=data.refund_reference,
                    return_id=ret.id,
                ),
                actor_user_id=actor_user_id,
                ip_address=ip_address,
                request_id=request_id,
            )
            # Re-lock ret after inner commit
            ret = db.execute(
                _return_stmt().where(ReturnRequest.id == return_id).with_for_update()
            ).scalar_one()
            orig_order = db.execute(
                order_service._order_detail_stmt().where(Order.id == ret.order_id).with_for_update()
            ).scalar_one()

    elif ret.return_type == "replacement":
        now = datetime.now(timezone.utc)
        rep_number = f"REP-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}"
        inventory_service.commit_stock_for_order(
            db,
            lines=[(ri.order_item.variant_id, ri.quantity) for ri in ret.items],
            order_reference=rep_number,
            actor_user_id=actor_user_id,
        )
        rep_order = Order(
            order_number=rep_number,
            user_id=orig_order.user_id,
            status="confirmed",
            payment_status="paid",
            payment_provider=orig_order.payment_provider,
            currency_code=orig_order.currency_code,
            tax_inclusive=orig_order.tax_inclusive,
            subtotal_minor=0,
            discount_minor=0,
            tax_minor=0,
            shipping_minor=0,
            cod_fee_minor=0,
            total_minor=0,
            shipping_address_snapshot=orig_order.shipping_address_snapshot,
            billing_address_snapshot=orig_order.billing_address_snapshot,
            shipping_method_snapshot=orig_order.shipping_method_snapshot,
            notes=f"Replacement for return {ret.return_number} (order {orig_order.order_number})",
        )
        db.add(rep_order)
        db.flush()
        for ri in ret.items:
            oi = ri.order_item
            db.add(
                OrderItem(
                    order_id=rep_order.id,
                    vendor_id=oi.vendor_id,
                    product_id=oi.product_id,
                    variant_id=oi.variant_id,
                    product_type=oi.product_type,
                    service_kind=oi.service_kind,
                    sku_snapshot=oi.sku_snapshot,
                    title_snapshot=oi.title_snapshot,
                    quantity=ri.quantity,
                    unit_price_minor=0,
                    discount_minor=0,
                    tax_rate_bps=oi.tax_rate_bps,
                    tax_minor=0,
                    line_total_minor=0,
                    requires_serial=oi.requires_serial,
                    warranty_months_snapshot=oi.warranty_months_snapshot,
                    return_window_days_snapshot=oi.return_window_days_snapshot,
                )
            )
        db.add(
            OrderStatusHistory(
                order_id=rep_order.id,
                from_status=None,
                to_status="confirmed",
                actor_user_id=actor_user_id,
                note=f"Replacement order created for {ret.return_number}",
            )
        )
        ret.replacement_order_id = rep_order.id

    ret.status = "completed"
    if data.admin_notes is not None:
        ret.admin_notes = data.admin_notes
    if orig_order.status == "delivered":
        orig_order.status = "returned"
        db.add(
            OrderStatusHistory(
                order_id=orig_order.id,
                from_status="delivered",
                to_status="returned",
                actor_user_id=actor_user_id,
                note=f"Return {ret.return_number} completed",
            )
        )

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="return.complete",
        resource_type="return_request",
        resource_id=ret.id,
        after={
            "status": ret.status,
            "replacement_order_id": ret.replacement_order_id,
            "refund_amount_minor": ret.refund_amount_minor,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    order_service.emit_event(
        db,
        "return.completed",
        {
            "return_id": ret.id,
            "return_number": ret.return_number,
            "order_id": orig_order.id,
            "user_id": ret.user_id,
            "return_type": ret.return_type,
        },
    )
    db.commit()
    loaded = db.execute(_return_stmt().where(ReturnRequest.id == ret.id)).scalar_one()
    return _serialize_return(loaded)
