from __future__ import annotations

import calendar
from datetime import datetime, timezone
import uuid

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.models.inventory import SerialNumber
from app.models.order import Order, OrderItem, OrderItemSerial
from app.models.warranty import Warranty, WarrantyClaim
from app.schemas.warranty import WarrantyClaimCreate, WarrantyClaimUpdate, WarrantyRead
from app.services import audit_service, inventory_service, order_service


def _add_months(dt: datetime, months: int) -> datetime:
    month_idx = dt.month - 1 + months
    year = dt.year + month_idx // 12
    month = month_idx % 12 + 1
    day = min(dt.day, calendar.monthrange(year, month)[1])
    return dt.replace(year=year, month=month, day=day)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _serialize_warranty(w: Warranty) -> WarrantyRead:
    now = datetime.now(timezone.utc)
    ends = _aware(w.ends_at)
    effective_status = w.status
    if effective_status == "active" and ends < now:
        effective_status = "expired"
    valid = effective_status == "active" and ends >= now
    days_rem = max(0, (ends - now).days) if valid else 0
    return WarrantyRead(
        id=w.id,
        warranty_number=w.warranty_number,
        order_id=w.order_id,
        order_number=w.order.order_number,
        order_item_id=w.order_item_id,
        sku=w.order_item.sku_snapshot,
        title=w.order_item.title_snapshot,
        serial_value=w.serial_number.serial_value if w.serial_number else None,
        base_months=w.base_months,
        extended_months=w.extended_months,
        total_months=w.base_months + w.extended_months,
        starts_at=w.starts_at,
        ends_at=w.ends_at,
        status=effective_status,
        is_currently_valid=valid,
        days_remaining=days_rem,
    )


def _warranty_stmt():
    return select(Warranty).options(
        selectinload(Warranty.order),
        selectinload(Warranty.order_item),
        selectinload(Warranty.serial_number),
    )


def activate_warranties_for_order(
    db: Session,
    order: Order,
    *,
    delivered_at: datetime | None = None,
) -> list[Warranty]:
    """Activate warranties upon delivery (base + attached extended warranty add-ons).

    Idempotent: skips order items that already have warranty records.
    Runs inside caller's transaction (does not commit).
    """
    starts = delivered_at or datetime.now(timezone.utc)

    loaded_order = db.execute(
        select(Order)
        .where(Order.id == order.id)
        .options(
            selectinload(Order.items).selectinload(OrderItem.serial_assignments)
        )
    ).scalar_one()

    existing_item_ids = set(
        db.execute(
            select(Warranty.order_item_id).where(Warranty.order_id == loaded_order.id)
        ).scalars()
    )

    ext_by_parent: dict[int, int] = {}
    for item in loaded_order.items:
        if item.parent_order_item_id and item.extra_warranty_months_snapshot > 0:
            ext_by_parent[item.parent_order_item_id] = (
                ext_by_parent.get(item.parent_order_item_id, 0)
                + item.extra_warranty_months_snapshot
            )

    created: list[Warranty] = []
    for item in loaded_order.items:
        if item.id in existing_item_ids:
            continue
        base_m = item.warranty_months_snapshot
        ext_m = ext_by_parent.get(item.id, 0)
        total_m = base_m + ext_m
        if total_m <= 0:
            continue

        ends = _add_months(starts, total_m)
        active_serials = [s for s in item.serial_assignments if s.released_at is None]

        if active_serials:
            for assign in active_serials:
                w = Warranty(
                    warranty_number=f"WAR-{starts.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}",
                    order_id=loaded_order.id,
                    order_item_id=item.id,
                    serial_number_id=assign.serial_number_id,
                    user_id=loaded_order.user_id,
                    base_months=base_m,
                    extended_months=ext_m,
                    starts_at=starts,
                    ends_at=ends,
                    status="active",
                )
                db.add(w)
                created.append(w)
        else:
            w = Warranty(
                warranty_number=f"WAR-{starts.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}",
                order_id=loaded_order.id,
                order_item_id=item.id,
                serial_number_id=None,
                user_id=loaded_order.user_id,
                base_months=base_m,
                extended_months=ext_m,
                starts_at=starts,
                ends_at=ends,
                status="active",
            )
            db.add(w)
            created.append(w)

    if created:
        db.flush()
        order_service.emit_event(
            db,
            "warranty.activated",
            {
                "order_id": loaded_order.id,
                "order_number": loaded_order.order_number,
                "user_id": loaded_order.user_id,
                "warranty_count": len(created),
            },
        )
    return created


def void_warranties_for_return(
    db: Session, *, order_item_id: int, serial_number_id: int | None
) -> None:
    stmt = select(Warranty).where(
        Warranty.order_item_id == order_item_id, Warranty.status == "active"
    )
    if serial_number_id is not None:
        stmt = stmt.where(Warranty.serial_number_id == serial_number_id)
    for w in db.execute(stmt).scalars():
        w.status = "voided"
    db.flush()


def lookup_warranties(
    db: Session,
    *,
    serial_value: str | None = None,
    warranty_number: str | None = None,
    order_number: str | None = None,
    user_id: int | None = None,
) -> list[WarrantyRead]:
    stmt = _warranty_stmt()
    if serial_value:
        norm = inventory_service.normalize_serial(serial_value)
        stmt = stmt.join(SerialNumber, SerialNumber.id == Warranty.serial_number_id).where(
            SerialNumber.serial_value == norm
        )
    elif warranty_number:
        stmt = stmt.where(Warranty.warranty_number == warranty_number.strip().upper())
    elif order_number:
        stmt = stmt.join(Order, Order.id == Warranty.order_id).where(
            Order.order_number == order_number.strip().upper()
        )
    elif user_id is not None:
        stmt = stmt.where(Warranty.user_id == user_id)
    else:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "LOOKUP_QUERY_REQUIRED",
            "Provide serial_value, warranty_number, or order_number",
        )

    rows = list(db.execute(stmt.order_by(Warranty.id.desc())).scalars())
    return [_serialize_warranty(w) for w in rows]


def create_claim(
    db: Session,
    *,
    user_id: int,
    data: WarrantyClaimCreate,
) -> WarrantyClaim:
    w = db.execute(
        _warranty_stmt().where(Warranty.id == data.warranty_id)
    ).scalar_one_or_none()
    if w is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "WARRANTY_NOT_FOUND", "Warranty not found")
    if w.user_id != user_id:
        raise AppError(
            status.HTTP_403_FORBIDDEN, "FORBIDDEN", "You do not own this warranty"
        )
    now = datetime.now(timezone.utc)
    if w.status != "active" or _aware(w.ends_at) < now:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "WARRANTY_NOT_ACTIVE",
            "Warranty is expired or voided and cannot be claimed",
        )

    claim = WarrantyClaim(
        claim_number=f"CLM-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:8].upper()}",
        warranty_id=w.id,
        user_id=user_id,
        issue_description=data.issue_description.strip(),
        status="submitted",
    )
    db.add(claim)
    db.flush()
    order_service.emit_event(
        db,
        "warranty.claim_submitted",
        {
            "claim_id": claim.id,
            "claim_number": claim.claim_number,
            "warranty_id": w.id,
            "user_id": user_id,
        },
    )
    db.commit()
    db.refresh(claim)
    return claim


def list_claims(
    db: Session,
    *,
    user_id: int | None = None,
    claim_status: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[WarrantyClaim], int]:
    filters = []
    if user_id is not None:
        filters.append(WarrantyClaim.user_id == user_id)
    if claim_status:
        filters.append(WarrantyClaim.status == claim_status)
    total = int(db.execute(select(func.count(WarrantyClaim.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(WarrantyClaim)
            .where(*filters)
            .order_by(WarrantyClaim.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return rows, total


def update_claim_admin(
    db: Session,
    *,
    claim_id: int,
    data: WarrantyClaimUpdate,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> WarrantyClaim:
    claim = db.execute(
        select(WarrantyClaim)
        .where(WarrantyClaim.id == claim_id)
        .options(selectinload(WarrantyClaim.warranty).selectinload(Warranty.order_item))
        .with_for_update()
    ).scalar_one_or_none()
    if claim is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CLAIM_NOT_FOUND", "Warranty claim not found")

    before = {"status": claim.status, "resolution_notes": claim.resolution_notes}
    claim.status = data.status
    if data.resolution_notes is not None:
        claim.resolution_notes = data.resolution_notes

    if data.replacement_serial_value:
        norm = inventory_service.normalize_serial(data.replacement_serial_value)
        rep_sn = db.execute(
            select(SerialNumber).where(SerialNumber.serial_value == norm).with_for_update()
        ).scalar_one_or_none()
        if rep_sn is None:
            raise AppError(
                status.HTTP_404_NOT_FOUND,
                "SERIAL_NOT_FOUND",
                f"Replacement serial '{norm}' not found",
            )
        if rep_sn.variant_id != claim.warranty.order_item.variant_id:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "SERIAL_VARIANT_MISMATCH",
                "Replacement serial belongs to a different variant",
            )
        if rep_sn.status != "in_stock":
            raise AppError(
                status.HTTP_409_CONFLICT,
                "SERIAL_NOT_AVAILABLE",
                f"Replacement serial '{norm}' is not in_stock",
            )

        # Deduct replacement unit from stock, mark old serial defective, transfer warranty to new serial
        inventory_service.commit_stock_for_order(
            db,
            lines=[(rep_sn.variant_id, 1)],
            order_reference=claim.claim_number,
            actor_user_id=actor_user_id,
        )
        rep_sn.status = "delivered"
        claim.replacement_serial_id = rep_sn.id

        if claim.warranty.serial_number_id is not None:
            old_sn = db.get(SerialNumber, claim.warranty.serial_number_id)
            if old_sn is not None:
                old_sn.status = "defective"
            # Release old active assignment so partial unique index stays clean
            old_assign = db.execute(
                select(OrderItemSerial).where(
                    OrderItemSerial.serial_number_id == claim.warranty.serial_number_id,
                    OrderItemSerial.released_at.is_(None),
                )
            ).scalar_one_or_none()
            if old_assign is not None:
                old_assign.released_at = datetime.now(timezone.utc)

        db.add(
            OrderItemSerial(
                order_item_id=claim.warranty.order_item_id,
                serial_number_id=rep_sn.id,
                assigned_by_user_id=actor_user_id,
            )
        )
        claim.warranty.serial_number_id = rep_sn.id

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="warranty.claim_update",
        resource_type="warranty_claim",
        resource_id=claim.id,
        before=before,
        after={
            "status": claim.status,
            "resolution_notes": claim.resolution_notes,
            "replacement_serial_id": claim.replacement_serial_id,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    order_service.emit_event(
        db,
        "warranty.claim_updated",
        {
            "claim_id": claim.id,
            "claim_number": claim.claim_number,
            "user_id": claim.user_id,
            "status": claim.status,
        },
    )
    db.commit()
    db.refresh(claim)
    return claim
