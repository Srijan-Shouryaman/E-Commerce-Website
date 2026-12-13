from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import (
    ClientIp,
    CurrentUser,
    DbSession,
    Pagination,
    RequestId,
    require_permission,
)
from app.core.permissions import Permission
from app.core.rate_limit import rate_limit
from app.models.user import User
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.warranty import (
    WarrantyClaimCreate,
    WarrantyClaimRead,
    WarrantyClaimUpdate,
    WarrantyRead,
)
from app.services import warranty_service

router = APIRouter()


@router.get(
    "/warranties/lookup",
    response_model=list[WarrantyRead],
    dependencies=[rate_limit("warranty:lookup", limit=30, window_seconds=60)],
)
def lookup_warranty(
    db: DbSession,
    serial_value: str | None = Query(default=None),
    warranty_number: str | None = Query(default=None),
    order_number: str | None = Query(default=None),
):
    """Look up warranty coverage by serial/IMEI, warranty number, or order number."""
    return warranty_service.lookup_warranties(
        db,
        serial_value=serial_value,
        warranty_number=warranty_number,
        order_number=order_number,
    )


@router.get("/warranties/me", response_model=list[WarrantyRead])
def list_my_warranties(db: DbSession, current_user: CurrentUser):
    return warranty_service.lookup_warranties(db, user_id=current_user.id)


@router.post(
    "/warranties/claims",
    response_model=WarrantyClaimRead,
    status_code=status.HTTP_201_CREATED,
)
def submit_warranty_claim(
    body: WarrantyClaimCreate, db: DbSession, current_user: CurrentUser
):
    return warranty_service.create_claim(db, user_id=current_user.id, data=body)


@router.get("/warranties/claims", response_model=PaginatedResponse[WarrantyClaimRead])
def list_my_warranty_claims(
    db: DbSession,
    current_user: CurrentUser,
    pagination: Pagination,
    claim_status: str | None = Query(default=None, alias="status"),
):
    items, total = warranty_service.list_claims(
        db,
        user_id=current_user.id,
        claim_status=claim_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.get(
    "/admin/warranties/claims",
    response_model=PaginatedResponse[WarrantyClaimRead],
    dependencies=[Depends(require_permission(Permission.WARRANTY_READ))],
)
def list_warranty_claims_admin(
    db: DbSession,
    pagination: Pagination,
    claim_status: str | None = Query(default=None, alias="status"),
):
    items, total = warranty_service.list_claims(
        db,
        claim_status=claim_status,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.patch(
    "/admin/warranties/claims/{claim_id}",
    response_model=WarrantyClaimRead,
)
def update_warranty_claim_admin(
    claim_id: int,
    body: WarrantyClaimUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.WARRANTY_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return warranty_service.update_claim_admin(
        db,
        claim_id=claim_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
