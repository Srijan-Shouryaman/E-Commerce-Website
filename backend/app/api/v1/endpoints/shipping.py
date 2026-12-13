from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.dependencies import ClientIp, DbSession, RequestId, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.shipping import (
    ShippingOptionRead,
    ShippingRateCreate,
    ShippingRateRead,
    ShippingZoneCreate,
    ShippingZoneRead,
    ShippingZoneUpdate,
)
from app.services import shipping_zone_service

router = APIRouter()


@router.get("/shipping/options", response_model=list[ShippingOptionRead])
def get_shipping_options(
    db: DbSession,
    country_code: str = Query(default="IN", min_length=2, max_length=2),
    state: str | None = Query(default=None),
    postal_code: str | None = Query(default=None),
    order_subtotal_minor: int = Query(default=0, ge=0),
    total_weight_grams: int = Query(default=0, ge=0),
):
    """Return serviceable shipping rates and COD eligibility for a destination."""
    return shipping_zone_service.quote_shipping_options(
        db,
        country_code=country_code,
        state=state,
        postal_code=postal_code,
        order_subtotal_minor=order_subtotal_minor,
        total_weight_grams=total_weight_grams,
    )


@router.get(
    "/admin/shipping/zones",
    response_model=list[ShippingZoneRead],
    dependencies=[Depends(require_permission(Permission.SHIPPING_MANAGE))],
)
def list_shipping_zones(db: DbSession):
    return shipping_zone_service.list_zones(db, active_only=False)


@router.post(
    "/admin/shipping/zones",
    response_model=ShippingZoneRead,
    status_code=status.HTTP_201_CREATED,
)
def create_shipping_zone(
    body: ShippingZoneCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SHIPPING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return shipping_zone_service.create_zone(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/shipping/zones/{zone_id}", response_model=ShippingZoneRead)
def update_shipping_zone(
    zone_id: int,
    body: ShippingZoneUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SHIPPING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return shipping_zone_service.update_zone(
        db,
        zone_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post(
    "/admin/shipping/zones/{zone_id}/rates",
    response_model=ShippingRateRead,
    status_code=status.HTTP_201_CREATED,
)
def add_shipping_rate(
    zone_id: int,
    body: ShippingRateCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.SHIPPING_MANAGE))],
):
    return shipping_zone_service.add_rate(db, zone_id, body, actor_user_id=caller.id)
