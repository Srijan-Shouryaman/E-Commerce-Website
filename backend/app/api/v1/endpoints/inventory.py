from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import (
    ClientIp,
    DbSession,
    OptionalCurrentUser,
    Pagination,
    RequestId,
    require_permission,
)
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.inventory import (
    InventoryAdjustRequest,
    InventoryAdjustmentRead,
    InventoryRead,
    ReservationCreateRequest,
    ReservationRead,
    SerialBulkCreateRequest,
    SerialRead,
    SerialStatusUpdate,
)
from app.services import inventory_service

router = APIRouter()


@router.get("/inventory/variants/{variant_id}", response_model=InventoryRead)
def get_variant_availability(variant_id: int, db: DbSession):
    """Public/storefront stock availability lookup for a variant."""
    return inventory_service.get_inventory(db, variant_id)


@router.post(
    "/inventory/reservations",
    response_model=list[ReservationRead],
    status_code=status.HTTP_201_CREATED,
)
def create_checkout_reservation(
    body: ReservationCreateRequest,
    db: DbSession,
    current_user: OptionalCurrentUser,
):
    """Create a short-lived pre-order checkout stock hold (expires automatically if unpaid/unplaced)."""
    return inventory_service.reserve_stock(
        db,
        lines=[(i.variant_id, i.quantity) for i in body.items],
        user_id=current_user.id if current_user else None,
        hold_token=body.hold_token,
        ttl_minutes=body.ttl_minutes,
    )


@router.delete(
    "/inventory/reservations/{hold_token}",
    status_code=status.HTTP_200_OK,
)
def release_checkout_reservation(hold_token: str, db: DbSession):
    released = inventory_service.release_hold(db, hold_token=hold_token)
    return {"released": released}


# ---------------------------------------------------------------------------
# Admin / Warehouse Inventory Management
# ---------------------------------------------------------------------------


@router.get(
    "/admin/inventory/low-stock",
    response_model=PaginatedResponse[InventoryRead],
    dependencies=[Depends(require_permission(Permission.INVENTORY_READ))],
)
def list_low_stock(db: DbSession, pagination: Pagination):
    items, total = inventory_service.list_low_stock(
        db, page=pagination.page, page_size=pagination.page_size
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.post(
    "/admin/inventory/variants/{variant_id}/adjust",
    response_model=InventoryRead,
)
def adjust_variant_stock(
    variant_id: int,
    body: InventoryAdjustRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.INVENTORY_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return inventory_service.adjust_stock(
        db,
        variant_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.get(
    "/admin/inventory/adjustments",
    response_model=PaginatedResponse[InventoryAdjustmentRead],
    dependencies=[Depends(require_permission(Permission.INVENTORY_READ))],
)
def list_inventory_adjustments(
    db: DbSession,
    pagination: Pagination,
    variant_id: int | None = Query(default=None),
):
    items, total = inventory_service.list_adjustments(
        db, variant_id=variant_id, page=pagination.page, page_size=pagination.page_size
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.post(
    "/admin/inventory/reservations/expire",
    dependencies=[Depends(require_permission(Permission.INVENTORY_MANAGE))],
)
def expire_reservations(db: DbSession):
    expired = inventory_service.expire_stale_reservations(db)
    return {"expired": expired}


@router.post(
    "/admin/inventory/variants/{variant_id}/serials",
    response_model=list[SerialRead],
    status_code=status.HTTP_201_CREATED,
)
def register_serials(
    variant_id: int,
    body: SerialBulkCreateRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.INVENTORY_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return inventory_service.bulk_register_serials(
        db,
        variant_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.get(
    "/admin/inventory/serials",
    response_model=PaginatedResponse[SerialRead],
    dependencies=[Depends(require_permission(Permission.INVENTORY_READ))],
)
def list_serials(
    db: DbSession,
    pagination: Pagination,
    variant_id: int | None = Query(default=None),
    serial_status: str | None = Query(default=None, alias="status"),
    q: str | None = Query(default=None),
):
    items, total = inventory_service.list_serials(
        db,
        variant_id=variant_id,
        serial_status=serial_status,
        q=q,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.patch(
    "/admin/inventory/serials/{serial_id}",
    response_model=SerialRead,
)
def update_serial_status(
    serial_id: int,
    body: SerialStatusUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.INVENTORY_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return inventory_service.update_serial_status(
        db,
        serial_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
