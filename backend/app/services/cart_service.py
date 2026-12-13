from __future__ import annotations

import uuid

from fastapi import status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.core.errors import AppError
from app.models.cart import Cart, CartItem, WishlistItem
from app.models.product import ProductRelation, ProductVariant
from app.schemas.cart import (
    CartItemAddRequest,
    CartItemRead,
    CartItemUpdateRequest,
    CartRead,
    WishlistItemRead,
)
from app.services import pricing_service, settings_service


def _load_cart_stmt():
    return (
        select(Cart)
        .options(
            selectinload(Cart.items)
            .selectinload(CartItem.variant)
            .selectinload(ProductVariant.product)
        )
        .execution_options(populate_existing=True)
    )


def get_or_create_cart(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
) -> Cart:
    store = settings_service.get_store_settings(db)
    if user_id is not None:
        cart = db.execute(_load_cart_stmt().where(Cart.user_id == user_id)).scalar_one_or_none()
        if cart is None:
            cart = Cart(user_id=user_id, currency_code=store.currency_code)
            db.add(cart)
            db.commit()
            cart = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
        return cart

    if not (store.feature_flags or {}).get("guest_cart_enabled", True):
        raise AppError(
            status.HTTP_401_UNAUTHORIZED,
            "GUEST_CART_DISABLED",
            "Login is required to use the shopping cart",
        )

    token = guest_token.strip() if guest_token else None
    if token:
        cart = db.execute(_load_cart_stmt().where(Cart.guest_token == token)).scalar_one_or_none()
        if cart is not None:
            return cart
    else:
        token = uuid.uuid4().hex

    cart = Cart(guest_token=token, currency_code=store.currency_code)
    db.add(cart)
    db.commit()
    return db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()


def serialize_cart(
    db: Session,
    cart: Cart,
    *,
    country_code: str = "IN",
    region_code: str | None = None,
    postal_code: str | None = None,
) -> CartRead:
    quote_inputs = [
        pricing_service.QuoteItemInput(variant=item.variant, quantity=item.quantity)
        for item in cart.items
    ]
    quote = pricing_service.quote_items(
        db,
        lines=quote_inputs,
        country_code=country_code,
        region_code=region_code,
        postal_code=postal_code,
        coupon_code=cart.coupon_code,
        user_id=cart.user_id,
        strict_coupon=False,
    )
    items_out = [
        CartItemRead(
            id=item.id,
            variant_id=item.variant_id,
            product_id=item.variant.product_id,
            parent_cart_item_id=item.parent_cart_item_id,
            sku=item.variant.sku,
            product_name=item.variant.product.name,
            variant_title=item.variant.title,
            product_type=item.variant.product.product_type,
            service_kind=item.variant.product.service_kind,
            quantity=item.quantity,
            unit_price_minor=item.variant.price_minor,
            line_subtotal_minor=item.variant.price_minor * item.quantity,
            added_at=item.added_at,
        )
        for item in cart.items
    ]
    return CartRead(
        id=cart.id,
        user_id=cart.user_id,
        guest_token=cart.guest_token,
        coupon_code=quote.coupon_code,
        currency_code=quote.currency_code,
        items=items_out,
        quote=quote,
    )


def add_item(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
    data: CartItemAddRequest,
) -> CartRead:
    cart = get_or_create_cart(db, user_id=user_id, guest_token=guest_token)
    variant = db.execute(
        select(ProductVariant)
        .where(ProductVariant.id == data.variant_id)
        .options(selectinload(ProductVariant.product))
    ).scalar_one_or_none()
    if variant is None or not variant.is_active or not variant.product.is_active:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "VARIANT_NOT_AVAILABLE", "Product variant is not available"
        )

    if data.parent_cart_item_id is not None:
        parent = next((i for i in cart.items if i.id == data.parent_cart_item_id), None)
        if parent is None:
            raise AppError(
                status.HTTP_404_NOT_FOUND,
                "PARENT_CART_ITEM_NOT_FOUND",
                "Parent cart item not found in this cart",
            )
        if variant.product.product_type != "service":
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ADDON_ITEM",
                "Only service add-on products can be attached to a parent cart item",
            )
        # Verify the add-on is allowed for the parent product
        has_rel = db.execute(
            select(ProductRelation.id).where(
                ProductRelation.product_id == parent.variant.product_id,
                ProductRelation.related_product_id == variant.product_id,
                ProductRelation.relation_type == "addon",
            )
        ).first()
        if has_rel is None:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "ADDON_NOT_ELIGIBLE",
                "Selected add-on is not eligible for this product",
            )

    existing = next(
        (
            i
            for i in cart.items
            if i.variant_id == data.variant_id
            and i.parent_cart_item_id == data.parent_cart_item_id
        ),
        None,
    )
    if existing is not None:
        existing.quantity += data.quantity
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                variant_id=data.variant_id,
                parent_cart_item_id=data.parent_cart_item_id,
                quantity=data.quantity,
            )
        )

    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def update_item(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
    item_id: int,
    data: CartItemUpdateRequest,
) -> CartRead:
    cart = get_or_create_cart(db, user_id=user_id, guest_token=guest_token)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CART_ITEM_NOT_FOUND", "Cart item not found")
    item.quantity = data.quantity
    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def remove_item(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
    item_id: int,
) -> CartRead:
    cart = get_or_create_cart(db, user_id=user_id, guest_token=guest_token)
    item = next((i for i in cart.items if i.id == item_id), None)
    if item is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CART_ITEM_NOT_FOUND", "Cart item not found")
    db.delete(item)
    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def apply_coupon(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
    code: str,
) -> CartRead:
    cart = get_or_create_cart(db, user_id=user_id, guest_token=guest_token)
    if not cart.items:
        raise AppError(status.HTTP_400_BAD_REQUEST, "EMPTY_CART", "Cannot apply coupon to an empty cart")
    quote_inputs = [
        pricing_service.QuoteItemInput(variant=i.variant, quantity=i.quantity) for i in cart.items
    ]
    coupon, _, _ = pricing_service.validate_coupon(
        db, code=code, lines=quote_inputs, user_id=user_id
    )
    cart.coupon_code = coupon.code
    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def remove_coupon(
    db: Session,
    *,
    user_id: int | None,
    guest_token: str | None,
) -> CartRead:
    cart = get_or_create_cart(db, user_id=user_id, guest_token=guest_token)
    cart.coupon_code = None
    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def merge_guest_cart(db: Session, *, user_id: int, guest_token: str) -> CartRead:
    """Merge a guest cart (including parent/add-on relationships) into the logged-in user's cart."""
    user_cart = get_or_create_cart(db, user_id=user_id, guest_token=None)
    guest_cart = db.execute(
        _load_cart_stmt().where(Cart.guest_token == guest_token.strip())
    ).scalar_one_or_none()
    if guest_cart is None:
        return serialize_cart(db, user_cart)

    # First merge top-level items and record old_id -> new_item mapping for add-on children
    parent_map: dict[int, CartItem] = {}
    for g_item in guest_cart.items:
        if g_item.parent_cart_item_id is not None:
            continue
        existing = next(
            (
                u_item
                for u_item in user_cart.items
                if u_item.variant_id == g_item.variant_id and u_item.parent_cart_item_id is None
            ),
            None,
        )
        if existing is not None:
            existing.quantity += g_item.quantity
            parent_map[g_item.id] = existing
        else:
            new_item = CartItem(
                cart_id=user_cart.id,
                variant_id=g_item.variant_id,
                parent_cart_item_id=None,
                quantity=g_item.quantity,
            )
            db.add(new_item)
            db.flush()
            user_cart.items.append(new_item)
            parent_map[g_item.id] = new_item

    # Now merge attached add-on children under their mapped parents
    for g_item in guest_cart.items:
        if g_item.parent_cart_item_id is None:
            continue
        mapped_parent = parent_map.get(g_item.parent_cart_item_id)
        if mapped_parent is None:
            continue
        existing_child = next(
            (
                u_item
                for u_item in user_cart.items
                if u_item.variant_id == g_item.variant_id
                and u_item.parent_cart_item_id == mapped_parent.id
            ),
            None,
        )
        if existing_child is not None:
            existing_child.quantity += g_item.quantity
        else:
            db.add(
                CartItem(
                    cart_id=user_cart.id,
                    variant_id=g_item.variant_id,
                    parent_cart_item_id=mapped_parent.id,
                    quantity=g_item.quantity,
                )
            )

    if not user_cart.coupon_code and guest_cart.coupon_code:
        user_cart.coupon_code = guest_cart.coupon_code

    db.delete(guest_cart)
    db.commit()
    refreshed = db.execute(_load_cart_stmt().where(Cart.id == user_cart.id)).scalar_one()
    return serialize_cart(db, refreshed)


def clear_cart(db: Session, cart: Cart) -> None:
    """Clear items and coupon inside caller's transaction (used after order placement)."""
    cart.items.clear()
    cart.coupon_code = None
    db.flush()


# ---------------------------------------------------------------------------
# Wishlist (Authenticated)
# ---------------------------------------------------------------------------


def _ensure_wishlist_enabled(db: Session) -> None:
    store = settings_service.get_store_settings(db)
    if not (store.feature_flags or {}).get("wishlist_enabled", True):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "FEATURE_DISABLED",
            "Wishlist is disabled in store settings",
        )


def _serialize_wishlist_item(row: WishlistItem) -> WishlistItemRead:
    return WishlistItemRead(
        id=row.id,
        variant_id=row.variant_id,
        product_id=row.variant.product_id,
        sku=row.variant.sku,
        product_name=row.variant.product.name,
        variant_title=row.variant.title,
        price_minor=row.variant.price_minor,
        created_at=row.created_at,
    )


def list_wishlist(db: Session, user_id: int) -> list[WishlistItemRead]:
    _ensure_wishlist_enabled(db)
    rows = list(
        db.execute(
            select(WishlistItem)
            .where(WishlistItem.user_id == user_id)
            .options(selectinload(WishlistItem.variant).selectinload(ProductVariant.product))
            .order_by(WishlistItem.id.desc())
        ).scalars()
    )
    return [_serialize_wishlist_item(r) for r in rows]


def add_to_wishlist(db: Session, user_id: int, variant_id: int) -> WishlistItemRead:
    _ensure_wishlist_enabled(db)
    variant = db.execute(
        select(ProductVariant)
        .where(ProductVariant.id == variant_id)
        .options(selectinload(ProductVariant.product))
    ).scalar_one_or_none()
    if variant is None or not variant.is_active or not variant.product.is_active:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "VARIANT_NOT_AVAILABLE", "Product variant is not available"
        )
    existing = db.execute(
        select(WishlistItem)
        .where(WishlistItem.user_id == user_id, WishlistItem.variant_id == variant_id)
        .options(selectinload(WishlistItem.variant).selectinload(ProductVariant.product))
    ).scalar_one_or_none()
    if existing is not None:
        return _serialize_wishlist_item(existing)

    row = WishlistItem(user_id=user_id, variant_id=variant_id)
    db.add(row)
    db.commit()
    loaded = db.execute(
        select(WishlistItem)
        .where(WishlistItem.id == row.id)
        .options(selectinload(WishlistItem.variant).selectinload(ProductVariant.product))
    ).scalar_one()
    return _serialize_wishlist_item(loaded)


def remove_from_wishlist(db: Session, user_id: int, variant_id: int) -> None:
    _ensure_wishlist_enabled(db)
    row = db.execute(
        select(WishlistItem).where(
            WishlistItem.user_id == user_id, WishlistItem.variant_id == variant_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "WISHLIST_ITEM_NOT_FOUND", "Item not in wishlist")
    db.delete(row)
    db.commit()


def move_wishlist_to_cart(db: Session, user_id: int, variant_id: int) -> CartRead:
    _ensure_wishlist_enabled(db)
    row = db.execute(
        select(WishlistItem).where(
            WishlistItem.user_id == user_id, WishlistItem.variant_id == variant_id
        )
    ).scalar_one_or_none()
    if row is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "WISHLIST_ITEM_NOT_FOUND", "Item not in wishlist")
    db.delete(row)
    db.flush()
    return add_item(
        db,
        user_id=user_id,
        guest_token=None,
        data=CartItemAddRequest(variant_id=variant_id, quantity=1),
    )
