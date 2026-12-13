from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import ClientIp, DbSession, RequestId, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.pricing import (
    CouponCreate,
    CouponRead,
    CouponUpdate,
    TaxRuleCreate,
    TaxRuleRead,
    TaxRuleUpdate,
)
from app.services import pricing_service

router = APIRouter()


@router.get(
    "/admin/pricing/tax-rules",
    response_model=list[TaxRuleRead],
    dependencies=[Depends(require_permission(Permission.PRICING_MANAGE))],
)
def list_tax_rules(db: DbSession):
    return pricing_service.list_tax_rules(db, active_only=False)


@router.post(
    "/admin/pricing/tax-rules",
    response_model=TaxRuleRead,
    status_code=status.HTTP_201_CREATED,
)
def create_tax_rule(
    body: TaxRuleCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PRICING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return pricing_service.create_tax_rule(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/pricing/tax-rules/{rule_id}", response_model=TaxRuleRead)
def update_tax_rule(
    rule_id: int,
    body: TaxRuleUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PRICING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return pricing_service.update_tax_rule(
        db, rule_id, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.get(
    "/admin/pricing/coupons",
    response_model=list[CouponRead],
    dependencies=[Depends(require_permission(Permission.PRICING_MANAGE))],
)
def list_coupons(db: DbSession):
    return pricing_service.list_coupons(db)


@router.post(
    "/admin/pricing/coupons",
    response_model=CouponRead,
    status_code=status.HTTP_201_CREATED,
)
def create_coupon(
    body: CouponCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PRICING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return pricing_service.create_coupon(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/pricing/coupons/{coupon_id}", response_model=CouponRead)
def update_coupon(
    coupon_id: int,
    body: CouponUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.PRICING_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return pricing_service.update_coupon(
        db, coupon_id, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )
