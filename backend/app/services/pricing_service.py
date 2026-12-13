from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import fnmatch

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.models.pricing import Coupon, CouponRedemption, TaxRule
from app.models.product import ProductVariant
from app.schemas.pricing import (
    CouponCreate,
    CouponUpdate,
    PricedLineRead,
    PricingQuoteRead,
    TaxRuleCreate,
    TaxRuleUpdate,
)
from app.services import audit_service, settings_service


@dataclass(frozen=True)
class QuoteItemInput:
    variant: ProductVariant
    quantity: int


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _mul_bps_round(amount_minor: int, bps: int) -> int:
    """Integer half-up percentage calculation in basis points (10000 bps = 100%)."""
    return (amount_minor * bps + 5000) // 10000


def _tax_from_inclusive(net_minor: int, rate_bps: int) -> int:
    """Extract embedded tax component from a tax-inclusive price using integer arithmetic."""
    if rate_bps <= 0 or net_minor <= 0:
        return 0
    denom = 10000 + rate_bps
    return (net_minor * rate_bps + denom // 2) // denom


def _tax_exclusive(net_minor: int, rate_bps: int) -> int:
    if rate_bps <= 0 or net_minor <= 0:
        return 0
    return _mul_bps_round(net_minor, rate_bps)


# ---------------------------------------------------------------------------
# Admin Tax Rules & Coupons CRUD
# ---------------------------------------------------------------------------


def list_tax_rules(db: Session, *, active_only: bool = False) -> list[TaxRule]:
    stmt = select(TaxRule).order_by(TaxRule.priority.desc(), TaxRule.id.asc())
    if active_only:
        stmt = stmt.where(TaxRule.is_active.is_(True))
    return list(db.execute(stmt).scalars())


def create_tax_rule(
    db: Session,
    data: TaxRuleCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> TaxRule:
    rule = TaxRule(
        name=data.name.strip(),
        tax_class_code=data.tax_class_code.strip().lower(),
        country_code=data.country_code.upper(),
        region_code=data.region_code.upper() if data.region_code else None,
        postal_pattern=data.postal_pattern.strip() if data.postal_pattern else None,
        rate_bps=data.rate_bps,
        priority=data.priority,
        is_active=data.is_active,
    )
    db.add(rule)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="pricing.tax_rule.create",
        resource_type="tax_rule",
        resource_id=rule.id,
        after={"name": rule.name, "tax_class_code": rule.tax_class_code, "rate_bps": rule.rate_bps},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(rule)
    return rule


def update_tax_rule(
    db: Session,
    rule_id: int,
    data: TaxRuleUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> TaxRule:
    rule = db.get(TaxRule, rule_id)
    if rule is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "TAX_RULE_NOT_FOUND", "Tax rule not found")
    fields = data.model_dump(exclude_unset=True)
    if "country_code" in fields and fields["country_code"]:
        fields["country_code"] = fields["country_code"].upper()
    if "region_code" in fields and fields["region_code"]:
        fields["region_code"] = fields["region_code"].upper()
    for k, v in fields.items():
        setattr(rule, k, v)
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="pricing.tax_rule.update",
        resource_type="tax_rule",
        resource_id=rule.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(rule)
    return rule


def list_coupons(db: Session) -> list[Coupon]:
    return list(db.execute(select(Coupon).order_by(Coupon.id.desc())).scalars())


def create_coupon(
    db: Session,
    data: CouponCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Coupon:
    code = data.code.strip().upper()
    if db.execute(select(Coupon.id).where(Coupon.code == code)).first() is not None:
        raise AppError(
            status.HTTP_409_CONFLICT, "COUPON_CODE_EXISTS", f"Coupon '{code}' already exists"
        )
    if data.discount_type == "percent_bps" and not (1 <= data.value <= 10000):
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_COUPON_VALUE",
            "percent_bps value must be between 1 and 10000",
        )
    if data.discount_type == "fixed_minor" and data.value <= 0:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_COUPON_VALUE",
            "fixed_minor value must be > 0",
        )
    if data.starts_at and data.ends_at and _aware(data.starts_at) >= _aware(data.ends_at):
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_COUPON_WINDOW",
            "starts_at must be earlier than ends_at",
        )

    coupon = Coupon(
        code=code,
        description=data.description,
        discount_type=data.discount_type,
        value=0 if data.discount_type == "free_shipping" else data.value,
        min_order_minor=data.min_order_minor,
        max_discount_minor=data.max_discount_minor,
        usage_limit=data.usage_limit,
        per_user_limit=data.per_user_limit,
        applicable_category_ids=data.applicable_category_ids,
        applicable_product_ids=data.applicable_product_ids,
        starts_at=data.starts_at,
        ends_at=data.ends_at,
        is_active=data.is_active,
    )
    db.add(coupon)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="pricing.coupon.create",
        resource_type="coupon",
        resource_id=coupon.id,
        after={"code": coupon.code, "discount_type": coupon.discount_type, "value": coupon.value},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(coupon)
    return coupon


def update_coupon(
    db: Session,
    coupon_id: int,
    data: CouponUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Coupon:
    coupon = db.get(Coupon, coupon_id)
    if coupon is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "COUPON_NOT_FOUND", "Coupon not found")
    fields = data.model_dump(exclude_unset=True)
    for k, v in fields.items():
        setattr(coupon, k, v)
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="pricing.coupon.update",
        resource_type="coupon",
        resource_id=coupon.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(coupon)
    return coupon


# ---------------------------------------------------------------------------
# Tax Matching, Coupon Validation & Server-Side Quote Engine
# ---------------------------------------------------------------------------


def resolve_tax_rate_bps(
    rules: list[TaxRule],
    *,
    tax_class_code: str,
    country_code: str,
    region_code: str | None,
    postal_code: str | None,
    default_rate_bps: int,
) -> int:
    country = country_code.upper()
    region = region_code.upper() if region_code else None
    postal = postal_code.strip() if postal_code else None
    tclass = tax_class_code.lower()

    best: TaxRule | None = None
    best_score: tuple[int, int] = (-1, -1)

    for rule in rules:
        if not rule.is_active:
            continue
        if rule.tax_class_code.lower() != tclass:
            continue
        if rule.country_code.upper() != country:
            continue
        if rule.region_code and rule.region_code.upper() != region:
            continue
        if rule.postal_pattern:
            if not postal or not fnmatch.fnmatch(postal, rule.postal_pattern):
                continue

        specificity = (1 if rule.region_code else 0) + (2 if rule.postal_pattern else 0)
        score = (rule.priority, specificity)
        if score > best_score:
            best_score = score
            best = rule

    return best.rate_bps if best is not None else default_rate_bps


def validate_coupon(
    db: Session,
    *,
    code: str,
    lines: list[QuoteItemInput],
    user_id: int | None = None,
    lock_for_update: bool = False,
) -> tuple[Coupon, list[int], int]:
    """Validate a coupon and return (coupon, eligible_line_indexes, total_discount_minor)."""
    norm = code.strip().upper()
    stmt = select(Coupon).where(Coupon.code == norm)
    if lock_for_update:
        stmt = stmt.with_for_update()
    coupon = db.execute(stmt).scalar_one_or_none()
    if coupon is None or not coupon.is_active:
        raise AppError(status.HTTP_400_BAD_REQUEST, "INVALID_COUPON", "Coupon is invalid or inactive")

    now = datetime.now(timezone.utc)
    if coupon.starts_at and _aware(coupon.starts_at) > now:
        raise AppError(status.HTTP_400_BAD_REQUEST, "COUPON_NOT_STARTED", "Coupon is not active yet")
    if coupon.ends_at and _aware(coupon.ends_at) < now:
        raise AppError(status.HTTP_400_BAD_REQUEST, "COUPON_EXPIRED", "Coupon has expired")
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise AppError(
            status.HTTP_400_BAD_REQUEST, "COUPON_USAGE_EXCEEDED", "Coupon usage limit reached"
        )
    if coupon.per_user_limit is not None and user_id is not None:
        user_uses = int(
            db.execute(
                select(func.count(CouponRedemption.id)).where(
                    CouponRedemption.coupon_id == coupon.id,
                    CouponRedemption.user_id == user_id,
                )
            ).scalar_one()
        )
        if user_uses >= coupon.per_user_limit:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "COUPON_USER_LIMIT_EXCEEDED",
                "You have already used this coupon the maximum number of times",
            )

    subtotal_all = sum(item.variant.price_minor * item.quantity for item in lines)
    if subtotal_all < coupon.min_order_minor:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "COUPON_MIN_ORDER_NOT_MET",
            f"Minimum order amount of {coupon.min_order_minor} minor units required for this coupon",
        )

    cat_filter = set(coupon.applicable_category_ids or [])
    prod_filter = set(coupon.applicable_product_ids or [])

    eligible_idxs: list[int] = []
    for idx, item in enumerate(lines):
        prod = item.variant.product
        if cat_filter and prod.category_id not in cat_filter:
            continue
        if prod_filter and prod.id not in prod_filter:
            continue
        eligible_idxs.append(idx)

    if not eligible_idxs:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "COUPON_NOT_APPLICABLE",
            "Coupon does not apply to any items in your cart",
        )

    eligible_subtotal = sum(
        lines[idx].variant.price_minor * lines[idx].quantity for idx in eligible_idxs
    )

    if coupon.discount_type == "free_shipping":
        discount_minor = 0
    elif coupon.discount_type == "percent_bps":
        discount_minor = _mul_bps_round(eligible_subtotal, coupon.value)
        if coupon.max_discount_minor is not None:
            discount_minor = min(discount_minor, coupon.max_discount_minor)
    else:
        discount_minor = min(coupon.value, eligible_subtotal)

    return coupon, eligible_idxs, discount_minor


def quote_items(
    db: Session,
    *,
    lines: list[QuoteItemInput],
    country_code: str = "IN",
    region_code: str | None = None,
    postal_code: str | None = None,
    coupon_code: str | None = None,
    shipping_minor: int = 0,
    cod_fee_minor: int = 0,
    user_id: int | None = None,
    strict_coupon: bool = True,
) -> PricingQuoteRead:
    """Server-side pricing calculator (strictly integer minor units)."""
    store = settings_service.get_store_settings(db)
    rules = list_tax_rules(db, active_only=True)

    line_subtotals = [item.variant.price_minor * item.quantity for item in lines]
    subtotal_minor = sum(line_subtotals)

    applied_code: str | None = None
    free_shipping = False
    line_discounts = [0] * len(lines)

    if coupon_code and lines:
        try:
            coupon, eligible_idxs, total_discount = validate_coupon(
                db, code=coupon_code, lines=lines, user_id=user_id
            )
            applied_code = coupon.code
            if coupon.discount_type == "free_shipping":
                free_shipping = True
            elif total_discount > 0:
                eligible_sub = sum(line_subtotals[i] for i in eligible_idxs)
                allocated = 0
                for pos, idx in enumerate(eligible_idxs):
                    if pos == len(eligible_idxs) - 1:
                        share = total_discount - allocated
                    else:
                        share = (total_discount * line_subtotals[idx]) // eligible_sub
                    share = min(share, line_subtotals[idx])
                    line_discounts[idx] = share
                    allocated += share
        except AppError:
            if strict_coupon:
                raise

    effective_shipping = 0 if free_shipping else shipping_minor

    priced_lines: list[PricedLineRead] = []
    total_tax = 0
    total_discount_sum = sum(line_discounts)

    for idx, item in enumerate(lines):
        prod = item.variant.product
        sub = line_subtotals[idx]
        disc = line_discounts[idx]
        net = sub - disc
        rate_bps = resolve_tax_rate_bps(
            rules,
            tax_class_code=prod.tax_class_code,
            country_code=country_code,
            region_code=region_code,
            postal_code=postal_code,
            default_rate_bps=store.default_tax_rate_bps,
        )
        if store.tax_inclusive:
            tax = _tax_from_inclusive(net, rate_bps)
            line_total = net
        else:
            tax = _tax_exclusive(net, rate_bps)
            line_total = net + tax

        total_tax += tax
        priced_lines.append(
            PricedLineRead(
                variant_id=item.variant.id,
                product_id=prod.id,
                sku=item.variant.sku,
                title=f"{prod.name} - {item.variant.title}",
                product_type=prod.product_type,
                quantity=item.quantity,
                unit_price_minor=item.variant.price_minor,
                line_subtotal_minor=sub,
                discount_minor=disc,
                tax_rate_bps=rate_bps,
                tax_minor=tax,
                line_total_minor=line_total,
            )
        )

    grand_total = sum(l.line_total_minor for l in priced_lines) + effective_shipping + cod_fee_minor

    return PricingQuoteRead(
        currency_code=store.currency_code,
        tax_inclusive=store.tax_inclusive,
        coupon_code=applied_code,
        free_shipping=free_shipping,
        subtotal_minor=subtotal_minor,
        discount_minor=total_discount_sum,
        tax_minor=total_tax,
        shipping_minor=effective_shipping,
        cod_fee_minor=cod_fee_minor,
        total_minor=grand_total,
        lines=priced_lines,
    )


def record_coupon_redemption(
    db: Session,
    *,
    coupon_code: str,
    user_id: int | None,
    order_id: int,
    discount_minor: int,
) -> None:
    """Increment coupon usage atomically inside the order transaction."""
    coupon = db.execute(
        select(Coupon).where(Coupon.code == coupon_code.strip().upper()).with_for_update()
    ).scalar_one_or_none()
    if coupon is None:
        return
    if coupon.usage_limit is not None and coupon.used_count >= coupon.usage_limit:
        raise AppError(
            status.HTTP_409_CONFLICT, "COUPON_USAGE_EXCEEDED", "Coupon usage limit reached"
        )
    coupon.used_count += 1
    db.add(
        CouponRedemption(
            coupon_id=coupon.id,
            user_id=user_id,
            order_id=order_id,
            discount_minor=discount_minor,
        )
    )
    db.flush()


def load_variants_with_products(db: Session, variant_ids: list[int]) -> dict[int, ProductVariant]:
    if not variant_ids:
        return {}
    rows = db.execute(
        select(ProductVariant)
        .where(ProductVariant.id.in_(set(variant_ids)))
        .options(selectinload(ProductVariant.product))
    ).scalars()
    return {v.id: v for v in rows}
