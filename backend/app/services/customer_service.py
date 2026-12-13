from __future__ import annotations

from datetime import datetime, timezone

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.address import Address
from app.models.customer_profile import CustomerProfile
from app.models.user import User
from app.schemas.customer import (
    AddressCreate,
    AddressUpdate,
    CustomerCodBlockUpdate,
    CustomerProfileUpdate,
)
from app.services import audit_service


def get_or_create_profile(db: Session, user_id: int) -> CustomerProfile:
    user = db.get(User, user_id)
    if user is None:
        raise AppError(
            status_code=status.HTTP_404_NOT_FOUND,
            code="USER_NOT_FOUND",
            message="User not found",
        )
    profile = db.get(CustomerProfile, user_id)
    if profile is None:
        profile = CustomerProfile(user_id=user_id)
        db.add(profile)
        db.commit()
        db.refresh(profile)
    return profile


def update_own_profile(
    db: Session, user_id: int, data: CustomerProfileUpdate
) -> CustomerProfile:
    profile = get_or_create_profile(db, user_id)
    fields = data.model_dump(exclude_unset=True)
    for k, v in fields.items():
        setattr(profile, k, v)
    db.commit()
    db.refresh(profile)
    return profile


def set_cod_block(
    db: Session,
    *,
    user_id: int,
    data: CustomerCodBlockUpdate,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> CustomerProfile:
    profile = get_or_create_profile(db, user_id)
    before = {
        "cod_blocked": profile.cod_blocked,
        "cod_blocked_reason": profile.cod_blocked_reason,
    }

    profile.cod_blocked = data.cod_blocked
    if data.cod_blocked:
        profile.cod_blocked_reason = data.reason
        profile.cod_blocked_at = datetime.now(timezone.utc)
        profile.cod_blocked_by_user_id = actor_user_id
    else:
        profile.cod_blocked_reason = None
        profile.cod_blocked_at = None
        profile.cod_blocked_by_user_id = None

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="customer.cod_block_update",
        resource_type="customer_profile",
        resource_id=user_id,
        before=before,
        after={
            "cod_blocked": profile.cod_blocked,
            "cod_blocked_reason": profile.cod_blocked_reason,
        },
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(profile)
    return profile


# ---------------------------------------------------------------------------
# Customer Addresses (strictly ownership-enforced)
# ---------------------------------------------------------------------------


def list_addresses(db: Session, user_id: int) -> list[Address]:
    return list(
        db.execute(
            select(Address).where(Address.user_id == user_id).order_by(Address.id.desc())
        ).scalars()
    )


def get_owned_address(db: Session, user_id: int, address_id: int) -> Address:
    addr = db.execute(
        select(Address).where(Address.id == address_id, Address.user_id == user_id)
    ).scalar_one_or_none()
    if addr is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ADDRESS_NOT_FOUND", "Address not found")
    return addr


def _clear_default_flags(
    db: Session,
    user_id: int,
    *,
    shipping: bool = False,
    billing: bool = False,
    exclude_id: int | None = None,
) -> None:
    rows = db.execute(select(Address).where(Address.user_id == user_id)).scalars()
    for a in rows:
        if exclude_id is not None and a.id == exclude_id:
            continue
        if shipping and a.is_default_shipping:
            a.is_default_shipping = False
        if billing and a.is_default_billing:
            a.is_default_billing = False


def create_address(db: Session, user_id: int, data: AddressCreate) -> Address:
    if data.is_default_shipping or data.is_default_billing:
        _clear_default_flags(
            db,
            user_id,
            shipping=data.is_default_shipping,
            billing=data.is_default_billing,
        )
    addr = Address(
        user_id=user_id,
        label=data.label,
        recipient_name=data.recipient_name.strip(),
        phone=data.phone.strip(),
        line1=data.line1.strip(),
        line2=data.line2.strip() if data.line2 else None,
        city=data.city.strip(),
        state=data.state.strip(),
        postal_code=data.postal_code.strip(),
        country_code=data.country_code.upper(),
        is_default_shipping=data.is_default_shipping,
        is_default_billing=data.is_default_billing,
    )
    db.add(addr)
    db.commit()
    db.refresh(addr)
    return addr


def update_address(
    db: Session, user_id: int, address_id: int, data: AddressUpdate
) -> Address:
    addr = get_owned_address(db, user_id, address_id)
    fields = data.model_dump(exclude_unset=True)
    if fields.get("country_code"):
        fields["country_code"] = fields["country_code"].upper()
    if fields.get("is_default_shipping") or fields.get("is_default_billing"):
        _clear_default_flags(
            db,
            user_id,
            shipping=bool(fields.get("is_default_shipping")),
            billing=bool(fields.get("is_default_billing")),
            exclude_id=addr.id,
        )
    for k, v in fields.items():
        setattr(addr, k, v)
    db.commit()
    db.refresh(addr)
    return addr


def delete_address(db: Session, user_id: int, address_id: int) -> None:
    addr = get_owned_address(db, user_id, address_id)
    db.delete(addr)
    db.commit()
