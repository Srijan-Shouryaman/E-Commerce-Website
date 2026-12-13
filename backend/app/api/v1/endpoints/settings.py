from typing import Annotated

from fastapi import APIRouter, Depends

from app.api.dependencies import ClientIp, DbSession, RequestId, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.settings import (
    PublicStoreSettingsRead,
    StoreSettingsRead,
    StoreSettingsUpdate,
)
from app.services import settings_service

router = APIRouter()


@router.get("/settings", response_model=PublicStoreSettingsRead)
def get_public_settings(db: DbSession):
    """Public storefront configuration (currency, COD status, feature toggles)."""
    return settings_service.get_store_settings(db)


@router.get(
    "/admin/settings",
    response_model=StoreSettingsRead,
    dependencies=[Depends(require_permission(Permission.SETTINGS_READ))],
)
def get_admin_settings(db: DbSession):
    return settings_service.get_store_settings(db)


@router.patch("/admin/settings", response_model=StoreSettingsRead)
def update_admin_settings(
    body: StoreSettingsUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SETTINGS_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return settings_service.update_store_settings(
        db,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
