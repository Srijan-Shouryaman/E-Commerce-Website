from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import ClientIp, DbSession, RequestId, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.customer import CustomerCodBlockUpdate, CustomerProfileRead
from app.services import customer_service

router = APIRouter()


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
