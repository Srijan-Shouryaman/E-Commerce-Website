from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import ClientIp, CurrentUser, DbSession, RequestId, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.customer import (
    AddressCreate,
    AddressRead,
    AddressUpdate,
    CustomerCodBlockUpdate,
    CustomerProfileRead,
    CustomerProfileUpdate,
)
from app.services import customer_service

router = APIRouter()


# ---------------------------------------------------------------------------
# Customer Self-Service Profile & Addresses
# ---------------------------------------------------------------------------


@router.get("/customers/me/profile", response_model=CustomerProfileRead)
def get_my_profile(db: DbSession, current_user: CurrentUser):
    return customer_service.get_or_create_profile(db, current_user.id)


@router.patch("/customers/me/profile", response_model=CustomerProfileRead)
def update_my_profile(
    body: CustomerProfileUpdate, db: DbSession, current_user: CurrentUser
):
    return customer_service.update_own_profile(db, current_user.id, body)


@router.get("/customers/me/addresses", response_model=list[AddressRead])
def list_my_addresses(db: DbSession, current_user: CurrentUser):
    return customer_service.list_addresses(db, current_user.id)


@router.post(
    "/customers/me/addresses",
    response_model=AddressRead,
    status_code=status.HTTP_201_CREATED,
)
def create_my_address(body: AddressCreate, db: DbSession, current_user: CurrentUser):
    return customer_service.create_address(db, current_user.id, body)


@router.patch("/customers/me/addresses/{address_id}", response_model=AddressRead)
def update_my_address(
    address_id: int, body: AddressUpdate, db: DbSession, current_user: CurrentUser
):
    return customer_service.update_address(db, current_user.id, address_id, body)


@router.delete(
    "/customers/me/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT
)
def delete_my_address(address_id: int, db: DbSession, current_user: CurrentUser) -> None:
    customer_service.delete_address(db, current_user.id, address_id)


# ---------------------------------------------------------------------------
# Admin Customer Risk Controls
# ---------------------------------------------------------------------------


@router.get(
    "/admin/customers/{user_id}/profile",
    response_model=CustomerProfileRead,
    dependencies=[Depends(require_permission(Permission.CUSTOMERS_MANAGE))],
)
def get_customer_profile_admin(user_id: int, db: DbSession):
    return customer_service.get_or_create_profile(db, user_id)


@router.patch(
    "/admin/customers/{user_id}/cod-block",
    response_model=CustomerProfileRead,
)
def update_customer_cod_block(
    user_id: int,
    body: CustomerCodBlockUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CUSTOMERS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    """Block or unblock Cash on Delivery for a specific customer."""
    return customer_service.set_cod_block(
        db,
        user_id=user_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
