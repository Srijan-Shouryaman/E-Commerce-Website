from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import (
    ClientIp,
    CurrentUser,
    DbSession,
    Pagination,
    RequestId,
    has_permissions,
    require_permission,
)
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.fulfillment import (
    ReturnCompleteRequest,
    ReturnCreateRequest,
    ReturnDecisionRequest,
    ReturnInspectRequest,
    ReturnRead,
    ShipmentCreateRequest,
    ShipmentRead,
    ShipmentStatusUpdateRequest,
)
from app.services import fulfillment_service

router = APIRouter()


# ---------------------------------------------------------------------------
# Shipments & Tracking
# ---------------------------------------------------------------------------


@router.get("/orders/{order_id}/shipments", response_model=list[ShipmentRead])
def list_order_shipments(order_id: int, db: DbSession, current_user: CurrentUser):
    allow_any = has_permissions(current_user, Permission.ORDERS_READ)
    return fulfillment_service.list_order_shipments(
        db, order_id=order_id, user_id=current_user.id, allow_any=allow_any
    )


@router.post(
    "/admin/orders/{order_id}/shipments",
    response_model=ShipmentRead,
    status_code=status.HTTP_201_CREATED,
)
def create_order_shipment(
    order_id: int,
    body: ShipmentCreateRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SHIPPING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return fulfillment_service.create_shipment(
        db,
        order_id=order_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.patch("/admin/shipments/{shipment_id}/status", response_model=ShipmentRead)
def update_shipment_status(
    shipment_id: int,
    body: ShipmentStatusUpdateRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SHIPPING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return fulfillment_service.update_shipment_status(
        db,
        shipment_id=shipment_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


# ---------------------------------------------------------------------------
# Returns & Replacements
# ---------------------------------------------------------------------------


@router.post("/returns", response_model=ReturnRead, status_code=status.HTTP_201_CREATED)
def request_return(body: ReturnCreateRequest, db: DbSession, current_user: CurrentUser):
    return fulfillment_service.request_return(db, user_id=current_user.id, data=body)


@router.get("/returns", response_model=PaginatedResponse[ReturnRead])
def list_my_returns(
    db: DbSession,
    current_user: CurrentUser,
    pagination: Pagination,
    return_status: str | None = Query(default=None, alias="status"),
):
    items, total = fulfillment_service.list_returns(
        db,
        user_id=current_user.id,
        return_status=return_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.get(
    "/admin/returns",
    response_model=PaginatedResponse[ReturnRead],
    dependencies=[Depends(require_permission(Permission.RETURNS_READ))],
)
def list_returns_admin(
    db: DbSession,
    pagination: Pagination,
    user_id: int | None = Query(default=None),
    return_status: str | None = Query(default=None, alias="status"),
):
    items, total = fulfillment_service.list_returns(
        db,
        user_id=user_id,
        return_status=return_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.post("/admin/returns/{return_id}/decision", response_model=ReturnRead)
def decide_return(
    return_id: int,
    body: ReturnDecisionRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.RETURNS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return fulfillment_service.decide_return(
        db,
        return_id=return_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post("/admin/returns/{return_id}/inspect", response_model=ReturnRead)
def inspect_return(
    return_id: int,
    body: ReturnInspectRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.RETURNS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return fulfillment_service.inspect_return(
        db,
        return_id=return_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post("/admin/returns/{return_id}/complete", response_model=ReturnRead)
def complete_return(
    return_id: int,
    body: ReturnCompleteRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.RETURNS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return fulfillment_service.complete_return(
        db,
        return_id=return_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
