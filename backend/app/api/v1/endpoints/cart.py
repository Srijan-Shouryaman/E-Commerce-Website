from typing import Annotated

from fastapi import APIRouter, Header, Query, Response, status

from app.api.dependencies import CurrentUser, DbSession, OptionalCurrentUser
from app.schemas.cart import (
    CartCouponRequest,
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartMergeRequest,
    CartRead,
    WishlistAddRequest,
    WishlistItemRead,
)
from app.services import cart_service

router = APIRouter()

CartTokenHeader = Annotated[str | None, Header(alias="X-Cart-Token")]


def _echo_guest_token(response: Response, cart: CartRead) -> CartRead:
    if cart.guest_token:
        response.headers["X-Cart-Token"] = cart.guest_token
    return cart


@router.get("/cart", response_model=CartRead)
def get_cart(
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
    country_code: str = Query(default="IN", min_length=2, max_length=2),
    region_code: str | None = Query(default=None),
    postal_code: str | None = Query(default=None),
):
    cart = cart_service.get_or_create_cart(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
    )
    out = cart_service.serialize_cart(
        db, cart, country_code=country_code, region_code=region_code, postal_code=postal_code
    )
    return _echo_guest_token(response, out)


@router.post("/cart/items", response_model=CartRead, status_code=status.HTTP_201_CREATED)
def add_cart_item(
    body: CartItemAddRequest,
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
):
    out = cart_service.add_item(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
        data=body,
    )
    return _echo_guest_token(response, out)


@router.patch("/cart/items/{item_id}", response_model=CartRead)
def update_cart_item(
    item_id: int,
    body: CartItemUpdateRequest,
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
):
    out = cart_service.update_item(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
        item_id=item_id,
        data=body,
    )
    return _echo_guest_token(response, out)


@router.delete("/cart/items/{item_id}", response_model=CartRead)
def remove_cart_item(
    item_id: int,
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
):
    out = cart_service.remove_item(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
        item_id=item_id,
    )
    return _echo_guest_token(response, out)


@router.post("/cart/coupon", response_model=CartRead)
def apply_cart_coupon(
    body: CartCouponRequest,
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
):
    out = cart_service.apply_coupon(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
        code=body.code,
    )
    return _echo_guest_token(response, out)


@router.delete("/cart/coupon", response_model=CartRead)
def remove_cart_coupon(
    response: Response,
    db: DbSession,
    current_user: OptionalCurrentUser,
    guest_token: CartTokenHeader = None,
):
    out = cart_service.remove_coupon(
        db,
        user_id=current_user.id if current_user else None,
        guest_token=guest_token,
    )
    return _echo_guest_token(response, out)


@router.post("/cart/merge", response_model=CartRead)
def merge_guest_cart(
    body: CartMergeRequest,
    db: DbSession,
    current_user: CurrentUser,
):
    """Merge a guest cart into the authenticated user's cart after login."""
    return cart_service.merge_guest_cart(
        db, user_id=current_user.id, guest_token=body.guest_token
    )


# ---------------------------------------------------------------------------
# Wishlist (Authenticated)
# ---------------------------------------------------------------------------


@router.get("/wishlist", response_model=list[WishlistItemRead])
def list_wishlist(db: DbSession, current_user: CurrentUser):
    return cart_service.list_wishlist(db, current_user.id)


@router.post("/wishlist", response_model=WishlistItemRead, status_code=status.HTTP_201_CREATED)
def add_to_wishlist(body: WishlistAddRequest, db: DbSession, current_user: CurrentUser):
    return cart_service.add_to_wishlist(db, current_user.id, body.variant_id)


@router.delete("/wishlist/{variant_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_from_wishlist(variant_id: int, db: DbSession, current_user: CurrentUser) -> None:
    cart_service.remove_from_wishlist(db, current_user.id, variant_id)


@router.post("/wishlist/{variant_id}/move-to-cart", response_model=CartRead)
def move_wishlist_item_to_cart(variant_id: int, db: DbSession, current_user: CurrentUser):
    return cart_service.move_wishlist_to_cart(db, current_user.id, variant_id)
