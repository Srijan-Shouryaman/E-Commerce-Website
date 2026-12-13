from __future__ import annotations

from datetime import datetime, timezone

from fastapi import status
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.customer_profile import CustomerProfile
from app.models.user import User
from app.schemas.customer import CustomerCodBlockUpdate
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
        db.flush()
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
