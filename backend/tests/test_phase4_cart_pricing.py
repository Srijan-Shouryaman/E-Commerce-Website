from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient


def _setup_products_and_addons(client: TestClient, admin_headers: dict[str, str]) -> dict:
    c_phones = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Phones", "slug": "phones"},
        headers=admin_headers,
    ).json()
    c_srv = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Services", "slug": "services"},
        headers=admin_headers,
    ).json()

    phone = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "PixelCraft 9",
            "category_id": c_phones["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 12,
            "tax_class_code": "electronics_18",
            "variants": [
                {"sku": "PC9-256", "title": "256GB", "price_minor": 5000000}  # ₹50,000.00
            ],
        },
        headers=admin_headers,
    ).json()

    warranty = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "1-Year Extended Warranty",
            "category_id": c_srv["id"],
            "product_type": "service",
            "service_kind": "extended_warranty",
            "extra_warranty_months": 12,
            "tax_class_code": "services_18",
            "variants": [
                {"sku": "EXT-WAR-1Y", "title": "+12 Months", "price_minor": 300000}  # ₹3,000.00
            ],
        },
        headers=admin_headers,
    ).json()

    unlinked_srv = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "TV Wall Mount Installation",
            "category_id": c_srv["id"],
            "product_type": "service",
            "service_kind": "installation",
            "variants": [{"sku": "INST-TV", "title": "Standard", "price_minor": 100000}],
        },
        headers=admin_headers,
    ).json()

    # Link warranty as eligible addon for phone
    client.post(
        f"/api/v1/admin/catalog/products/{phone['id']}/relations",
        json={"related_product_id": warranty["id"], "relation_type": "addon"},
        headers=admin_headers,
    )

    return {
        "c_phones": c_phones,
        "phone": phone,
        "phone_variant_id": phone["variants"][0]["id"],
        "warranty_variant_id": warranty["variants"][0]["id"],
        "unlinked_srv_variant_id": unlinked_srv["variants"][0]["id"],
    }


def test_guest_cart_addons_and_merge_on_login(
    client: TestClient, admin_headers, customer_headers
):
    data = _setup_products_and_addons(client, admin_headers)

    # Guest adds phone -> receives X-Cart-Token
    r1 = client.post(
        "/api/v1/cart/items",
        json={"variant_id": data["phone_variant_id"], "quantity": 1},
    )
    assert r1.status_code == 201
    guest_token = r1.headers["X-Cart-Token"]
    cart1 = r1.json()
    assert cart1["guest_token"] == guest_token
    phone_line_id = cart1["items"][0]["id"]

    # Guest attaches eligible extended warranty add-on to that phone line
    r2 = client.post(
        "/api/v1/cart/items",
        json={
            "variant_id": data["warranty_variant_id"],
            "quantity": 1,
            "parent_cart_item_id": phone_line_id,
        },
        headers={"X-Cart-Token": guest_token},
    )
    assert r2.status_code == 201
    assert len(r2.json()["items"]) == 2
    assert r2.json()["quote"]["subtotal_minor"] == 5300000

    # Ineligible add-on (TV installation on a phone) is rejected
    bad_addon = client.post(
        "/api/v1/cart/items",
        json={
            "variant_id": data["unlinked_srv_variant_id"],
            "quantity": 1,
            "parent_cart_item_id": phone_line_id,
        },
        headers={"X-Cart-Token": guest_token},
    )
    assert bad_addon.status_code == 400
    assert bad_addon.json()["error"]["code"] == "ADDON_NOT_ELIGIBLE"

    # Authenticated customer already has 1 phone in their cart
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": data["phone_variant_id"], "quantity": 1},
        headers=customer_headers,
    )

    # Merge guest cart into logged-in cart
    merged = client.post(
        "/api/v1/cart/merge",
        json={"guest_token": guest_token},
        headers=customer_headers,
    )
    assert merged.status_code == 200
    m = merged.json()
    assert m["user_id"] is not None
    assert m["guest_token"] is None
    assert len(m["items"]) == 2
    phone_item = next(i for i in m["items"] if i["variant_id"] == data["phone_variant_id"])
    addon_item = next(i for i in m["items"] if i["variant_id"] == data["warranty_variant_id"])
    assert phone_item["quantity"] == 2
    assert addon_item["parent_cart_item_id"] == phone_item["id"]
    assert m["quote"]["subtotal_minor"] == 10300000


def test_pricing_tax_rules_and_coupons_integer_minor_units(
    client: TestClient, admin_headers, customer_headers
):
    data = _setup_products_and_addons(client, admin_headers)

    # Create tax rule: 18% GST for electronics_18 in India, 12% override for KA
    client.post(
        "/api/v1/admin/pricing/tax-rules",
        json={
            "name": "India GST 18%",
            "tax_class_code": "electronics_18",
            "country_code": "IN",
            "rate_bps": 1800,
            "priority": 10,
        },
        headers=admin_headers,
    )
    client.post(
        "/api/v1/admin/pricing/tax-rules",
        json={
            "name": "KA Special 12%",
            "tax_class_code": "electronics_18",
            "country_code": "IN",
            "region_code": "KA",
            "rate_bps": 1200,
            "priority": 20,
        },
        headers=admin_headers,
    )

    # Create 10% coupon capped at ₹2,000 (200000 paise) only for Phones category
    c_res = client.post(
        "/api/v1/admin/pricing/coupons",
        json={
            "code": "SAVE10",
            "discount_type": "percent_bps",
            "value": 1000,
            "min_order_minor": 1000000,
            "max_discount_minor": 200000,
            "applicable_category_ids": [data["c_phones"]["id"]],
        },
        headers=admin_headers,
    )
    assert c_res.status_code == 201

    # Expired coupon
    client.post(
        "/api/v1/admin/pricing/coupons",
        json={
            "code": "OLD50",
            "discount_type": "fixed_minor",
            "value": 50000,
            "ends_at": (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(),
        },
        headers=admin_headers,
    )

    # Add phone to cart
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": data["phone_variant_id"], "quantity": 1},
        headers=customer_headers,
    )

    # Expired coupon rejected
    exp = client.post(
        "/api/v1/cart/coupon", json={"code": "OLD50"}, headers=customer_headers
    )
    assert exp.status_code == 400
    assert exp.json()["error"]["code"] == "COUPON_EXPIRED"

    # Valid coupon applies 10% of 5,000,000 = 500,000, capped at 200,000 -> net 4,800,000
    applied = client.post(
        "/api/v1/cart/coupon", json={"code": "save10"}, headers=customer_headers
    )
    assert applied.status_code == 200
    q = applied.json()["quote"]
    assert q["coupon_code"] == "SAVE10"
    assert q["subtotal_minor"] == 5000000
    assert q["discount_minor"] == 200000
    assert q["tax_inclusive"] is True
    assert q["total_minor"] == 4800000
    # Embedded 18% GST in 4,800,000 = round(4800000 * 1800 / 11800) = 732203
    assert q["tax_minor"] == 732203

    # Switch to tax_exclusive and query with region_code=KA (12% rule)
    client.patch(
        "/api/v1/admin/settings",
        json={"tax_inclusive": False},
        headers=admin_headers,
    )
    ka_cart = client.get(
        "/api/v1/cart",
        params={"country_code": "IN", "region_code": "KA"},
        headers=customer_headers,
    ).json()
    q_ka = ka_cart["quote"]
    assert q_ka["tax_inclusive"] is False
    # 12% of 4,800,000 = 576,000 -> total 5,376,000
    assert q_ka["tax_minor"] == 576000
    assert q_ka["total_minor"] == 5376000


def test_wishlist_and_move_to_cart(client: TestClient, admin_headers, customer_headers):
    data = _setup_products_and_addons(client, admin_headers)

    # Guest cannot access wishlist
    assert client.get("/api/v1/wishlist").status_code == 401

    add = client.post(
        "/api/v1/wishlist",
        json={"variant_id": data["phone_variant_id"]},
        headers=customer_headers,
    )
    assert add.status_code == 201
    assert add.json()["sku"] == "PC9-256"

    items = client.get("/api/v1/wishlist", headers=customer_headers).json()
    assert len(items) == 1

    moved = client.post(
        f"/api/v1/wishlist/{data['phone_variant_id']}/move-to-cart",
        headers=customer_headers,
    )
    assert moved.status_code == 200
    assert len(moved.json()["items"]) == 1
    assert client.get("/api/v1/wishlist", headers=customer_headers).json() == []
