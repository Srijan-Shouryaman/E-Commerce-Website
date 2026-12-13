from __future__ import annotations

import math

from fastapi import status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.order import Order, OrderItem
from app.models.product import Product
from app.models.review import Review
from app.schemas.review import (
    ProductReviewsSummaryRead,
    ReviewCreate,
    ReviewModerateRequest,
    ReviewRead,
)
from app.services import audit_service, settings_service


def create_review(
    db: Session,
    *,
    user_id: int,
    product_id: int,
    data: ReviewCreate,
) -> Review:
    store = settings_service.get_store_settings(db)
    if not (store.feature_flags or {}).get("reviews_enabled", True):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "FEATURE_DISABLED",
            "Product reviews are disabled in store settings",
        )

    if db.get(Product, product_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")

    dup = db.execute(
        select(Review.id).where(Review.user_id == user_id, Review.product_id == product_id)
    ).first()
    if dup is not None:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "REVIEW_ALREADY_EXISTS",
            "You have already reviewed this product",
        )

    # Enforce verified purchase: user must have a delivered order containing this product
    verified_item = db.execute(
        select(OrderItem)
        .join(Order, Order.id == OrderItem.order_id)
        .where(
            Order.user_id == user_id,
            Order.status.in_(("delivered", "returned")),
            OrderItem.product_id == product_id,
        )
        .order_by(Order.id.desc())
    ).scalars().first()
    if verified_item is None:
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "VERIFIED_PURCHASE_REQUIRED",
            "Only customers with a delivered purchase of this product can submit a review",
        )

    review = Review(
        product_id=product_id,
        user_id=user_id,
        order_item_id=verified_item.id,
        rating=data.rating,
        title=data.title.strip() if data.title else None,
        body=data.body.strip() if data.body else None,
        is_verified_purchase=True,
        status="published",
    )
    db.add(review)
    db.commit()
    db.refresh(review)
    return review


def list_product_reviews(
    db: Session,
    *,
    product_id: int,
    page: int = 1,
    page_size: int = 20,
    include_hidden: bool = False,
) -> ProductReviewsSummaryRead:
    if db.get(Product, product_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")

    filters = [Review.product_id == product_id]
    if not include_hidden:
        filters.append(Review.status == "published")

    stats = db.execute(
        select(func.count(Review.id), func.avg(Review.rating)).where(*filters)
    ).one()
    total = int(stats[0] or 0)
    avg = round(float(stats[1]), 2) if stats[1] is not None else None

    rows = list(
        db.execute(
            select(Review)
            .where(*filters)
            .order_by(Review.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return ProductReviewsSummaryRead(
        product_id=product_id,
        average_rating=avg,
        review_count=total,
        items=[ReviewRead.model_validate(r) for r in rows],
        total=total,
        page=page,
        page_size=page_size,
        pages=math.ceil(total / page_size) if total > 0 else 0,
    )


def moderate_review(
    db: Session,
    *,
    review_id: int,
    data: ReviewModerateRequest,
    actor_user_id: int,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Review:
    review = db.get(Review, review_id)
    if review is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "REVIEW_NOT_FOUND", "Review not found")
    before = {"status": review.status}
    review.status = data.status
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="review.moderate",
        resource_type="review",
        resource_id=review.id,
        before=before,
        after={"status": review.status},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(review)
    return review
