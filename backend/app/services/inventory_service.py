from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta, timezone
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.models.inventory import (
    InventoryAdjustment,
    InventoryItem,
    SerialNumber,
    StockReservation,
)
from app.models.product import ProductVariant
from app.schemas.inventory import (
    InventoryAdjustRequest,
    InventoryRead,
    SerialBulkCreateRequest,
    SerialStatusUpdate,
)
from app.services import audit_service, settings_service

# Optional hook called when a variant hits or drops below its low-stock threshold
_low_stock_callback: Callable[[Session, InventoryItem], None] | None = None


def set_low_stock_callback(cb: Callable[[Session, InventoryItem], None] | None) -> None:
    global _low_stock_callback
    _low_stock_callback = cb


def normalize_serial(value: str) -> str:
    cleaned = value.strip().upper()
    if len(cleaned) < 3:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SERIAL",
            "Serial/IMEI must be at least 3 characters",
        )
    return cleaned


def _serialize_inventory(item: InventoryItem) -> InventoryRead:
    avail = item.on_hand - item.reserved
    return InventoryRead(
        id=item.id,
        variant_id=item.variant_id,
        vendor_id=item.vendor_id,
        on_hand=item.on_hand,
        reserved=item.reserved,
        available=avail,
        low_stock_threshold=item.low_stock_threshold,
        is_low_stock=avail <= item.low_stock_threshold,
        updated_at=item.updated_at,
    )


def _get_variant_with_product(db: Session, variant_id: int) -> ProductVariant:
    variant = db.execute(
        select(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .options(selectinload(ProductVariant.product))
    ).scalar_one_or_none()
    if variant is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "VARIANT_NOT_FOUND", "Variant not found")
    return variant


def get_or_create_inventory_locked(db: Session, variant_id: int) -> InventoryItem:
    """Fetch (or create) the variant's inventory row with FOR UPDATE row lock."""
    item = db.execute(
        select(InventoryItem)
        .where(InventoryItem.variant_id == variant_id)
        .with_for_update()
    ).scalar_one_or_none()
    if item is not None:
        return item

    variant = _get_variant_with_product(db, variant_id)
    store = settings_service.get_store_settings(db)
    item = InventoryItem(
        variant_id=variant.id,
        vendor_id=variant.product.vendor_id,
        on_hand=0,
        reserved=0,
        low_stock_threshold=store.low_stock_default_threshold,
    )
    db.add(item)
    db.flush()
    return db.execute(
        select(InventoryItem)
        .where(InventoryItem.id == item.id)
        .with_for_update()
    ).scalar_one()


def _maybe_trigger_low_stock(db: Session, item: InventoryItem) -> None:
    if item.available <= item.low_stock_threshold and _low_stock_callback is not None:
        _low_stock_callback(db, item)


def get_inventory(db: Session, variant_id: int) -> InventoryRead:
    _get_variant_with_product(db, variant_id)
    item = db.execute(
        select(InventoryItem).where(InventoryItem.variant_id == variant_id)
    ).scalar_one_or_none()
    if item is None:
        item = get_or_create_inventory_locked(db, variant_id)
        db.commit()
        db.refresh(item)
    return _serialize_inventory(item)


def list_low_stock(db: Session, page: int = 1, page_size: int = 20) -> tuple[list[InventoryRead], int]:
    cond = (InventoryItem.on_hand - InventoryItem.reserved) <= InventoryItem.low_stock_threshold
    total = int(db.execute(select(func.count(InventoryItem.id)).where(cond)).scalar_one())
    rows = list(
        db.execute(
            select(InventoryItem)
            .where(cond)
            .order_by((InventoryItem.on_hand - InventoryItem.reserved).asc(), InventoryItem.id.asc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return [_serialize_inventory(r) for r in rows], total


def adjust_stock(
    db: Session,
    variant_id: int,
    data: InventoryAdjustRequest,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> InventoryRead:
    if data.delta == 0 and data.low_stock_threshold is None:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "NOOP_ADJUSTMENT",
            "Provide a non-zero delta or low_stock_threshold",
        )

    expire_stale_reservations(db, variant_ids=[variant_id], commit=False)
    item = get_or_create_inventory_locked(db, variant_id)
    before = {
        "on_hand": item.on_hand,
        "reserved": item.reserved,
        "low_stock_threshold": item.low_stock_threshold,
    }

    new_on_hand = item.on_hand + data.delta
    if new_on_hand < item.reserved:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "INSUFFICIENT_STOCK",
            f"Cannot reduce on_hand ({item.on_hand}) below reserved ({item.reserved})",
        )
    if new_on_hand < 0:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "INSUFFICIENT_STOCK",
            "Stock on_hand cannot be negative",
        )

    item.on_hand = new_on_hand
    if data.low_stock_threshold is not None:
        item.low_stock_threshold = data.low_stock_threshold

    if data.delta != 0:
        db.add(
            InventoryAdjustment(
                variant_id=variant_id,
                delta=data.delta,
                reason=data.reason,
                actor_user_id=actor_user_id,
                note=data.note,
            )
        )

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="inventory.adjust",
        resource_type="inventory_item",
        resource_id=item.id,
        before=before,
        after={
            "on_hand": item.on_hand,
            "reserved": item.reserved,
            "low_stock_threshold": item.low_stock_threshold,
            "delta": data.delta,
            "reason": data.reason,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    _maybe_trigger_low_stock(db, item)
    db.commit()
    db.refresh(item)
    return _serialize_inventory(item)


def list_adjustments(
    db: Session,
    *,
    variant_id: int | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[InventoryAdjustment], int]:
    filters = []
    if variant_id is not None:
        filters.append(InventoryAdjustment.variant_id == variant_id)
    total = int(
        db.execute(select(func.count(InventoryAdjustment.id)).where(*filters)).scalar_one()
    )
    rows = list(
        db.execute(
            select(InventoryAdjustment)
            .where(*filters)
            .order_by(InventoryAdjustment.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return rows, total


# ---------------------------------------------------------------------------
# Pre-Order Reservations (may expire) & Order Stock Commit (never expires!)
# ---------------------------------------------------------------------------


def expire_stale_reservations(
    db: Session,
    *,
    variant_ids: list[int] | None = None,
    now: datetime | None = None,
    commit: bool = True,
) -> int:
    """Expire active checkout reservations whose expires_at has passed.

    Committed reservations (placed orders) are NEVER touched.
    """
    cutoff = now or datetime.now(timezone.utc)
    stmt = (
        select(StockReservation)
        .where(
            StockReservation.status == "active",
            StockReservation.expires_at <= cutoff,
        )
        .order_by(StockReservation.variant_id.asc(), StockReservation.id.asc())
        .with_for_update()
    )
    if variant_ids:
        stmt = stmt.where(StockReservation.variant_id.in_(variant_ids))

    expired_rows = list(db.execute(stmt).scalars())
    if not expired_rows:
        return 0

    by_variant: dict[int, int] = {}
    for row in expired_rows:
        row.status = "expired"
        by_variant[row.variant_id] = by_variant.get(row.variant_id, 0) + row.quantity

    for vid in sorted(by_variant):
        inv = get_or_create_inventory_locked(db, vid)
        inv.reserved = max(0, inv.reserved - by_variant[vid])

    if commit:
        db.commit()
    else:
        db.flush()
    return len(expired_rows)


def reserve_stock(
    db: Session,
    *,
    lines: list[tuple[int, int]],
    user_id: int | None = None,
    hold_token: str | None = None,
    ttl_minutes: int | None = None,
    commit: bool = True,
) -> list[StockReservation]:
    """Create temporary checkout stock holds (with TTL)."""
    token = hold_token or uuid.uuid4().hex
    store = settings_service.get_store_settings(db)
    ttl = ttl_minutes or store.reservation_ttl_minutes
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=ttl)

    # Aggregate quantities per variant and sort by variant_id to avoid deadlocks
    agg: dict[int, int] = {}
    for vid, qty in lines:
        if qty <= 0:
            raise AppError(status.HTTP_400_BAD_REQUEST, "INVALID_QUANTITY", "Quantity must be > 0")
        agg[vid] = agg.get(vid, 0) + qty

    sorted_vids = sorted(agg)
    expire_stale_reservations(db, variant_ids=sorted_vids, commit=False)

    created: list[StockReservation] = []
    for vid in sorted_vids:
        variant = _get_variant_with_product(db, vid)
        if variant.product.product_type != "physical":
            continue
        inv = get_or_create_inventory_locked(db, vid)
        needed = agg[vid]
        if inv.available < needed:
            raise AppError(
                status.HTTP_409_CONFLICT,
                "INSUFFICIENT_STOCK",
                f"Insufficient stock for SKU '{variant.sku}': requested {needed}, available {inv.available}",
            )
        inv.reserved += needed
        res = StockReservation(
            variant_id=vid,
            user_id=user_id,
            hold_token=token,
            quantity=needed,
            status="active",
            expires_at=expires_at,
        )
        db.add(res)
        created.append(res)

    if commit:
        db.commit()
        for r in created:
            db.refresh(r)
    else:
        db.flush()
    return created


def release_hold(db: Session, *, hold_token: str, commit: bool = True) -> int:
    """Release all active checkout reservations for a hold_token."""
    rows = list(
        db.execute(
            select(StockReservation)
            .where(
                StockReservation.hold_token == hold_token,
                StockReservation.status == "active",
            )
            .order_by(StockReservation.variant_id.asc())
            .with_for_update()
        ).scalars()
    )
    if not rows:
        return 0
    by_variant: dict[int, int] = {}
    for r in rows:
        r.status = "released"
        by_variant[r.variant_id] = by_variant.get(r.variant_id, 0) + r.quantity
    for vid in sorted(by_variant):
        inv = get_or_create_inventory_locked(db, vid)
        inv.reserved = max(0, inv.reserved - by_variant[vid])
    if commit:
        db.commit()
    else:
        db.flush()
    return len(rows)


def commit_stock_for_order(
    db: Session,
    *,
    lines: list[tuple[int, int]],
    order_reference: str,
    hold_token: str | None = None,
    actor_user_id: int | None = None,
) -> None:
    """Atomically commit stock when an order is placed (never expires afterwards).

    Runs inside the caller's transaction (does not commit).
    """
    agg: dict[int, int] = {}
    for vid, qty in lines:
        if qty > 0:
            agg[vid] = agg.get(vid, 0) + qty

    sorted_vids = sorted(agg)
    if not sorted_vids:
        return

    expire_stale_reservations(db, variant_ids=sorted_vids, commit=False)

    # Consume any active pre-order holds matching this hold_token first
    held_by_variant: dict[int, int] = {}
    if hold_token:
        holds = list(
            db.execute(
                select(StockReservation)
                .where(
                    StockReservation.hold_token == hold_token,
                    StockReservation.status == "active",
                    StockReservation.variant_id.in_(sorted_vids),
                )
                .order_by(StockReservation.variant_id.asc(), StockReservation.id.asc())
                .with_for_update()
            ).scalars()
        )
        for hold in holds:
            hold.status = "committed"
            held_by_variant[hold.variant_id] = held_by_variant.get(hold.variant_id, 0) + hold.quantity

    for vid in sorted_vids:
        variant = _get_variant_with_product(db, vid)
        if variant.product.product_type != "physical":
            continue
        inv = get_or_create_inventory_locked(db, vid)
        needed = agg[vid]
        held = held_by_variant.get(vid, 0)

        # Release the hold's reserved count before deducting permanent on_hand
        inv.reserved = max(0, inv.reserved - held)

        # Check remaining available stock covers the full needed quantity
        if inv.on_hand - inv.reserved < needed:
            raise AppError(
                status.HTTP_409_CONFLICT,
                "INSUFFICIENT_STOCK",
                f"Insufficient stock for SKU '{variant.sku}': requested {needed}, available {inv.on_hand - inv.reserved}",
            )

        inv.on_hand -= needed
        db.add(
            InventoryAdjustment(
                variant_id=vid,
                delta=-needed,
                reason="order_commit",
                reference_type="order",
                reference_id=order_reference,
                actor_user_id=actor_user_id,
                note=f"Committed for order {order_reference}",
            )
        )
        _maybe_trigger_low_stock(db, inv)

    db.flush()


def restore_stock(
    db: Session,
    *,
    lines: list[tuple[int, int]],
    reason: str,
    reference_type: str,
    reference_id: str,
    actor_user_id: int | None = None,
    note: str | None = None,
) -> None:
    """Restore committed stock (cancellation, refused delivery, or restockable return).

    Runs inside the caller's transaction (does not commit).
    """
    agg: dict[int, int] = {}
    for vid, qty in lines:
        if qty > 0:
            agg[vid] = agg.get(vid, 0) + qty

    for vid in sorted(agg):
        variant = _get_variant_with_product(db, vid)
        if variant.product.product_type != "physical":
            continue
        inv = get_or_create_inventory_locked(db, vid)
        qty = agg[vid]
        inv.on_hand += qty
        db.add(
            InventoryAdjustment(
                variant_id=vid,
                delta=qty,
                reason=reason,
                reference_type=reference_type,
                reference_id=reference_id,
                actor_user_id=actor_user_id,
                note=note,
            )
        )
    db.flush()


# ---------------------------------------------------------------------------
# Serial Numbers / IMEI Tracking
# ---------------------------------------------------------------------------


def bulk_register_serials(
    db: Session,
    variant_id: int,
    data: SerialBulkCreateRequest,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> list[SerialNumber]:
    variant = _get_variant_with_product(db, variant_id)
    if variant.product.product_type != "physical":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "SERIAL_NOT_APPLICABLE",
            "Serial numbers can only be registered for physical products",
        )

    normalized = [normalize_serial(item.serial_value) for item in data.items]
    if len(normalized) != len(set(normalized)):
        raise AppError(
            status.HTTP_409_CONFLICT,
            "DUPLICATE_SERIAL_IN_REQUEST",
            "Duplicate serial/IMEI values in request",
        )

    existing = list(
        db.execute(
            select(SerialNumber.serial_value).where(SerialNumber.serial_value.in_(normalized))
        ).scalars()
    )
    if existing:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "SERIAL_ALREADY_EXISTS",
            f"Serial/IMEI already registered: {', '.join(existing)}",
        )

    rows: list[SerialNumber] = []
    for item, norm in zip(data.items, normalized):
        row = SerialNumber(
            variant_id=variant_id,
            serial_value=norm,
            serial_type=item.serial_type,
            status="in_stock",
            notes=item.notes,
        )
        db.add(row)
        rows.append(row)

    if data.sync_stock:
        inv = get_or_create_inventory_locked(db, variant_id)
        inv.on_hand += len(rows)
        db.add(
            InventoryAdjustment(
                variant_id=variant_id,
                delta=len(rows),
                reason="restock",
                reference_type="serial_bulk_register",
                reference_id=str(variant_id),
                actor_user_id=actor_user_id,
                note=f"Registered {len(rows)} serial(s)/IMEI(s)",
            )
        )

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="inventory.serials.bulk_register",
        resource_type="product_variant",
        resource_id=variant_id,
        after={"count": len(rows), "sync_stock": data.sync_stock},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    for r in rows:
        db.refresh(r)
    return rows


def list_serials(
    db: Session,
    *,
    variant_id: int | None = None,
    serial_status: str | None = None,
    q: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[SerialNumber], int]:
    filters = []
    if variant_id is not None:
        filters.append(SerialNumber.variant_id == variant_id)
    if serial_status:
        filters.append(SerialNumber.status == serial_status)
    if q and q.strip():
        filters.append(SerialNumber.serial_value.ilike(f"%{q.strip().upper()}%"))

    total = int(db.execute(select(func.count(SerialNumber.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(SerialNumber)
            .where(*filters)
            .order_by(SerialNumber.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return rows, total


def update_serial_status(
    db: Session,
    serial_id: int,
    data: SerialStatusUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> SerialNumber:
    row = db.execute(
        select(SerialNumber).where(SerialNumber.id == serial_id).with_for_update()
    ).scalar_one_or_none()
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "SERIAL_NOT_FOUND", "Serial number not found")
    if row.status in {"allocated", "shipped", "delivered"}:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "SERIAL_IN_ACTIVE_ORDER",
            f"Cannot manually change serial status while '{row.status}'",
        )
    before = {"status": row.status, "notes": row.notes}
    row.status = data.status
    if data.notes is not None:
        row.notes = data.notes
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="inventory.serial.update_status",
        resource_type="serial_number",
        resource_id=row.id,
        before=before,
        after={"status": row.status, "notes": row.notes},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(row)
    return row
