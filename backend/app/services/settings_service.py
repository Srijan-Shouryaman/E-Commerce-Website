from __future__ import annotations

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.store_setting import DEFAULT_FEATURE_FLAGS, StoreSetting
from app.models.vendor import Vendor
from app.schemas.settings import StoreSettingsUpdate
from app.services import audit_service

DEFAULT_STORE_KEY = "default"
DEFAULT_VENDOR_SLUG = "default"


def get_store_settings(db: Session) -> StoreSetting:
    row = db.execute(
        select(StoreSetting).where(StoreSetting.store_key == DEFAULT_STORE_KEY)
    ).scalar_one_or_none()
    if row is None:
        row = StoreSetting(
            store_key=DEFAULT_STORE_KEY,
            feature_flags=dict(DEFAULT_FEATURE_FLAGS),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def get_default_vendor(db: Session) -> Vendor:
    vendor = db.execute(
        select(Vendor).where(Vendor.is_default.is_(True))
    ).scalar_one_or_none()
    if vendor is None:
        vendor = Vendor(
            name="Default Store Vendor",
            slug=DEFAULT_VENDOR_SLUG,
            is_default=True,
            is_active=True,
        )
        db.add(vendor)
        db.commit()
        db.refresh(vendor)
    return vendor


def _snapshot(row: StoreSetting) -> dict:
    return {
        "store_name": row.store_name,
        "currency_code": row.currency_code,
        "currency_minor_unit": row.currency_minor_unit,
        "tax_inclusive": row.tax_inclusive,
        "default_tax_rate_bps": row.default_tax_rate_bps,
        "cod_enabled": row.cod_enabled,
        "cod_min_order_minor": row.cod_min_order_minor,
        "cod_max_order_minor": row.cod_max_order_minor,
        "cod_fee_minor": row.cod_fee_minor,
        "cod_max_open_unpaid_orders": row.cod_max_open_unpaid_orders,
        "release_digital_before_payment": row.release_digital_before_payment,
        "reservation_ttl_minutes": row.reservation_ttl_minutes,
        "low_stock_default_threshold": row.low_stock_default_threshold,
        "feature_flags": dict(row.feature_flags or {}),
    }


def update_store_settings(
    db: Session,
    data: StoreSettingsUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> StoreSetting:
    row = get_store_settings(db)
    before = _snapshot(row)
    fields = data.model_dump(exclude_unset=True)

    if "currency_code" in fields and fields["currency_code"] is not None:
        fields["currency_code"] = fields["currency_code"].upper()

    new_min = fields.get("cod_min_order_minor", row.cod_min_order_minor)
    new_max = fields.get("cod_max_order_minor", row.cod_max_order_minor)
    if new_max > 0 and new_min > new_max:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_COD_BOUNDS",
            message="cod_min_order_minor cannot exceed cod_max_order_minor",
        )

    for key, value in fields.items():
        if key == "feature_flags" and value is not None:
            merged = dict(row.feature_flags or DEFAULT_FEATURE_FLAGS)
            merged.update(value)
            row.feature_flags = merged
        elif value is not None:
            setattr(row, key, value)

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="settings.update",
        resource_type="store_setting",
        resource_id=row.id,
        before=before,
        after=_snapshot(row),
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(row)
    return row
