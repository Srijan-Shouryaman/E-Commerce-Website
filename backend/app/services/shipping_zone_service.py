from __future__ import annotations

import fnmatch
import math

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.models.shipping import ShippingRate, ShippingZone
from app.schemas.shipping import (
    ShippingOptionRead,
    ShippingRateCreate,
    ShippingZoneCreate,
    ShippingZoneUpdate,
)
from app.services import audit_service


def list_zones(db: Session, *, active_only: bool = False) -> list[ShippingZone]:
    stmt = (
        select(ShippingZone)
        .options(selectinload(ShippingZone.rates))
        .order_by(ShippingZone.priority.desc(), ShippingZone.id.asc())
    )
    if active_only:
        stmt = stmt.where(ShippingZone.is_active.is_(True))
    return list(db.execute(stmt).scalars())


def create_zone(
    db: Session,
    data: ShippingZoneCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ShippingZone:
    name = data.name.strip()
    if db.execute(select(ShippingZone.id).where(ShippingZone.name == name)).first() is not None:
        raise AppError(
            status.HTTP_409_CONFLICT, "ZONE_NAME_EXISTS", f"Shipping zone '{name}' already exists"
        )
    zone = ShippingZone(
        name=name,
        country_codes=[c.upper() for c in data.country_codes],
        region_codes=[r.upper() for r in data.region_codes] if data.region_codes else None,
        postal_patterns=data.postal_patterns,
        cod_supported=data.cod_supported,
        is_active=data.is_active,
        priority=data.priority,
    )
    db.add(zone)
    db.flush()

    for rate in data.rates:
        zone.rates.append(ShippingRate(zone_id=zone.id, **rate.model_dump()))

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="shipping.zone.create",
        resource_type="shipping_zone",
        resource_id=zone.id,
        after={"name": zone.name, "cod_supported": zone.cod_supported},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return db.execute(
        select(ShippingZone)
        .where(ShippingZone.id == zone.id)
        .options(selectinload(ShippingZone.rates))
    ).scalar_one()


def update_zone(
    db: Session,
    zone_id: int,
    data: ShippingZoneUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ShippingZone:
    zone = db.get(ShippingZone, zone_id)
    if zone is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ZONE_NOT_FOUND", "Shipping zone not found")
    fields = data.model_dump(exclude_unset=True)
    if fields.get("country_codes"):
        fields["country_codes"] = [c.upper() for c in fields["country_codes"]]
    if fields.get("region_codes"):
        fields["region_codes"] = [r.upper() for r in fields["region_codes"]]
    for k, v in fields.items():
        setattr(zone, k, v)
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="shipping.zone.update",
        resource_type="shipping_zone",
        resource_id=zone.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return db.execute(
        select(ShippingZone)
        .where(ShippingZone.id == zone.id)
        .options(selectinload(ShippingZone.rates))
    ).scalar_one()


def add_rate(
    db: Session,
    zone_id: int,
    data: ShippingRateCreate,
    *,
    actor_user_id: int | None = None,
) -> ShippingRate:
    if db.get(ShippingZone, zone_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ZONE_NOT_FOUND", "Shipping zone not found")
    rate = ShippingRate(zone_id=zone_id, **data.model_dump())
    db.add(rate)
    db.commit()
    db.refresh(rate)
    return rate


def _zone_matches(
    zone: ShippingZone,
    *,
    country_code: str,
    state: str | None,
    postal_code: str | None,
) -> bool:
    if country_code.upper() not in {c.upper() for c in (zone.country_codes or [])}:
        return False
    if zone.region_codes:
        if not state or state.strip().upper() not in {r.upper() for r in zone.region_codes}:
            return False
    if zone.postal_patterns:
        if not postal_code:
            return False
        pc = postal_code.strip()
        if not any(fnmatch.fnmatch(pc, pat) for pat in zone.postal_patterns):
            return False
    return True


def match_zone(
    db: Session,
    *,
    country_code: str,
    state: str | None,
    postal_code: str | None,
) -> ShippingZone | None:
    zones = list_zones(db, active_only=True)
    for zone in zones:
        if _zone_matches(
            zone, country_code=country_code, state=state, postal_code=postal_code
        ):
            return zone
    return None


def compute_rate_price_minor(
    rate: ShippingRate,
    *,
    order_subtotal_minor: int,
    total_weight_grams: int,
) -> int:
    if rate.free_above_minor is not None and order_subtotal_minor >= rate.free_above_minor:
        return 0
    if rate.rate_type == "weight_based":
        kg = math.ceil(total_weight_grams / 1000) if total_weight_grams > 0 else 1
        return rate.base_price_minor + kg * rate.per_kg_minor
    return rate.base_price_minor


def quote_shipping_options(
    db: Session,
    *,
    country_code: str,
    state: str | None,
    postal_code: str | None,
    order_subtotal_minor: int = 0,
    total_weight_grams: int = 0,
) -> list[ShippingOptionRead]:
    zone = match_zone(
        db, country_code=country_code, state=state, postal_code=postal_code
    )
    if zone is None:
        return []
    options: list[ShippingOptionRead] = []
    for rate in zone.rates:
        if not rate.is_active:
            continue
        price = compute_rate_price_minor(
            rate,
            order_subtotal_minor=order_subtotal_minor,
            total_weight_grams=total_weight_grams,
        )
        options.append(
            ShippingOptionRead(
                rate_id=rate.id,
                zone_id=zone.id,
                zone_name=zone.name,
                carrier_code=rate.carrier_code,
                name=rate.name,
                price_minor=price,
                min_days=rate.min_days,
                max_days=rate.max_days,
                cod_supported=zone.cod_supported,
            )
        )
    return options
