from typing import Annotated

from fastapi import APIRouter, Depends, status

from app.api.dependencies import (
    ClientIp,
    CurrentUser,
    DbSession,
    Pagination,
    RequestId,
    require_permission,
)
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.review import (
    ProductReviewsSummaryRead,
    ReviewCreate,
    ReviewModerateRequest,
    ReviewRead,
)
from app.services import review_service

router = APIRouter()


@router.get(
    "/catalog/products/{product_id}/reviews",
    response_model=ProductReviewsSummaryRead,
)
def list_product_reviews(product_id: int, db: DbSession, pagination: Pagination):
    return review_service.list_product_reviews(
        db, product_id=product_id, page=pagination.page, page_size=pagination.page_size
    )


@router.post(
    "/catalog/products/{product_id}/reviews",
    response_model=ReviewRead,
    status_code=status.HTTP_201_CREATED,
)
def create_product_review(
    product_id: int,
    body: ReviewCreate,
    db: DbSession,
    current_user: CurrentUser,
):
    """Submit a verified-purchase product review (requires a delivered order)."""
    return review_service.create_review(
        db, user_id=current_user.id, product_id=product_id, data=body
    )


@router.patch("/admin/reviews/{review_id}", response_model=ReviewRead)
def moderate_review(
    review_id: int,
    body: ReviewModerateRequest,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.REVIEWS_MODERATE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return review_service.moderate_review(
        db,
        review_id=review_id,
        data=body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )
