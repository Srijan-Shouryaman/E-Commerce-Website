from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import bearer_headers


def _setup_store_for_checkout(client: TestClient, admin_headers: dict[str, str]) -> dict:
    # Configure COD settings: min ₹500, max ₹1,00,000, fee ₹49, cap 2 open unpaid COD orders
    client.patch(
        "/api/v1/admin/settings",
        json={
            "store_name": "Volt Electronics",
            "cod_enabled": True,
            "cod_min_order_minor": 50000,
            "cod_max_order_minor": 10000000,
            "cod_fee_minor": 4900,
            "cod_max_open_unpaid_orders": 2,
        },
        headers=admin_headers,
    )

    # Shipping zones: Metro (COD supported) & Remote Island (no COD)
    z_metro = client.post(
        "/api/v1/admin/shipping/zones",
        json={
            "name": "India Metro",
            "country_codes": ["IN"],
            "postal_patterns": ["560*", "400*", "110*"],
            "cod_supported": True,
            "priority": 10,
            "rates": [
                {
                    "name": "Standard Courier",
                    "carrier_code": "standard",
                    "rate_type": "flat",
                    "base_price_minor": 9900,
                    "free_above_minor": 5000000,
                    "min_days": 2,
                    "max_days": 4,
                }
            ],
        },
        headers=admin_headers,
    ).json()

    z_remote = client.post(
        "/api/v1/admin/shipping/zones",
        json={
            "name": "Remote Prepay Only",
            "country_codes": ["IN"],
            "postal_patterns": ["744*"],
            "cod_supported": False,
            "priority": 5,
            "rates": [
                {
                    "name": "Air Parcel",
                    "carrier_code": "express",
                    "rate_type": "flat",
                    "base_price_minor": 29900,
                    "min_days": 5,
                    "max_days": 8,
                }
            ],
        },
        headers=admin_headers,
    ).json()

    # Categories & products
    c_phones = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Smartphones", "slug": "smartphones"},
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
            "name": "VoltPhone 15",
            "category_id": c_phones["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 12,
            "return_window_days": 7,
            "variants": [
                {
                    "sku": "VP15-256",
                    "title": "256GB Midnight",
                    "price_minor": 4000000,  # ₹40,000.00
                    "weight_grams": 200,
                }
            ],
        },
        headers=admin_headers,
    ).json()
    phone_vid = phone["variants"][0]["id"]

    ext_war = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "1-Year Extended Care",
            "category_id": c_srv["id"],
            "product_type": "service",
            "service_kind": "extended_warranty",
            "extra_warranty_months": 12,
            "variants": [
                {"sku": "CARE-1Y", "title": "+12 Months", "price_minor": 250000}
            ],
        },
        headers=admin_headers,
    ).json()
    ext_vid = ext_war["variants"][0]["id"]

    client.post(
        f"/api/v1/admin/catalog/products/{phone['id']}/relations",
        json={"related_product_id": ext_war["id"], "relation_type": "addon"},
        headers=admin_headers,
    )

    digital = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "Cloud Security Key",
            "category_id": c_srv["id"],
            "product_type": "digital",
            "digital_delivery_meta": {"download_url": "https://cdn.store.test/sec-key"},
            "variants": [{"sku": "DIG-SEC-1", "title": "1-Year Key", "price_minor": 99900}],
        },
        headers=admin_headers,
    ).json()
    digital_vid = digital["variants"][0]["id"]

    # Register 3 phone IMEIs (syncs stock to 3)
    client.post(
        f"/api/v1/admin/inventory/variants/{phone_vid}/serials",
        json={
            "sync_stock": True,
            "items": [
                {"serial_value": "IMEI-990011223344551", "serial_type": "imei"},
                {"serial_value": "IMEI-990011223344552", "serial_type": "imei"},
                {"serial_value": "IMEI-990011223344553", "serial_type": "imei"},
            ],
        },
        headers=admin_headers,
    )

    return {
        "metro_rate_id": z_metro["rates"][0]["id"],
        "remote_rate_id": z_remote["rates"][0]["id"],
        "phone_vid": phone_vid,
        "ext_vid": ext_vid,
        "digital_vid": digital_vid,
    }


def _create_address(
    client: TestClient, headers: dict[str, str], postal_code: str = "560001", state: str = "KA"
) -> dict:
    res = client.post(
        "/api/v1/customers/me/addresses",
        json={
            "label": "Home",
            "recipient_name": "Priya Nair",
            "phone": "+919876543210",
            "line1": "42 MG Road",
            "city": "Bengaluru",
            "state": state,
            "postal_code": postal_code,
            "country_code": "IN",
            "is_default_shipping": True,
            "is_default_billing": True,
        },
        headers=headers,
    )
    assert res.status_code == 201
    return res.json()


def test_full_cod_checkout_pack_serials_deliver_collect_invoice_and_digital_gate(
    client: TestClient,
    admin_headers,
    warehouse_headers,
    customer_headers,
    make_user,
):
    setup = _setup_store_for_checkout(client, admin_headers)
    addr = _create_address(client, customer_headers, postal_code="560001")

    # Guest cannot place an order
    guest_checkout = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": addr["id"],
            "shipping_rate_id": setup["metro_rate_id"],
            "payment_provider": "cod",
        },
    )
    assert guest_checkout.status_code == 401

    # Add phone + attached extended warranty + digital product to cart
    c1 = client.post(
        "/api/v1/cart/items",
        json={"variant_id": setup["phone_vid"], "quantity": 1},
        headers=customer_headers,
    ).json()
    phone_cart_item_id = c1["items"][0]["id"]
    client.post(
        "/api/v1/cart/items",
        json={
            "variant_id": setup["ext_vid"],
            "quantity": 1,
            "parent_cart_item_id": phone_cart_item_id,
        },
        headers=customer_headers,
    )
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": setup["digital_vid"], "quantity": 1},
        headers=customer_headers,
    )

    # Idempotent checkout
    checkout_payload = {
        "shipping_address_id": addr["id"],
        "shipping_rate_id": setup["metro_rate_id"],
        "payment_provider": "cod",
    }
    o1 = client.post(
        "/api/v1/orders/checkout",
        json=checkout_payload,
        headers={**customer_headers, "Idempotency-Key": "order-idem-100"},
    )
    assert o1.status_code == 201
    order = o1.json()
    assert order["status"] == "confirmed"
    assert order["payment_status"] == "pending_cod"
    # Subtotal = 40,000 + 2,500 + 999 = 43,499 INR (4,349,900 paise); shipping 9,900; COD fee 4,900
    assert order["subtotal_minor"] == 4349900
    assert order["shipping_minor"] == 9900
    assert order["cod_fee_minor"] == 4900
    assert order["total_minor"] == 4364700
    # Stock committed immediately (3 -> 2)
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 2

    # Replaying the exact same Idempotency-Key returns the same order without deducting stock again
    o1_replay = client.post(
        "/api/v1/orders/checkout",
        json=checkout_payload,
        headers={**customer_headers, "Idempotency-Key": "order-idem-100"},
    )
    assert o1_replay.status_code == 201
    assert o1_replay.headers.get("X-Idempotency-Replayed") == "true"
    assert o1_replay.json()["id"] == order["id"]
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 2

    # Digital goods are NOT released before COD payment
    dig_blocked = client.get(
        f"/api/v1/orders/{order['id']}/digital-goods", headers=customer_headers
    )
    assert dig_blocked.status_code == 403
    assert dig_blocked.json()["error"]["code"] == "DIGITAL_GOODS_PAYMENT_REQUIRED"

    # Another customer cannot view this order or invoice (ownership enforced)
    other_user = make_user("other@store.test", roles=["customer"])
    other_headers = bearer_headers(other_user)
    assert client.get(f"/api/v1/orders/{order['id']}", headers=other_headers).status_code == 403
    assert (
        client.get(f"/api/v1/orders/{order['id']}/invoice", headers=other_headers).status_code
        == 403
    )

    # Warehouse tries to mark `packed` BEFORE assigning IMEI -> rejected!
    pack_fail = client.post(
        f"/api/v1/admin/orders/{order['id']}/status",
        json={"status": "packed"},
        headers=warehouse_headers,
    )
    assert pack_fail.status_code == 400
    assert pack_fail.json()["error"]["code"] == "SERIALS_REQUIRED_BEFORE_PACK"

    # Warehouse assigns IMEI during packing
    phone_order_item = next(i for i in order["items"] if i["sku_snapshot"] == "VP15-256")
    assign = client.post(
        f"/api/v1/admin/orders/{order['id']}/items/{phone_order_item['id']}/serials",
        json={"serial_values": ["IMEI-990011223344551"]},
        headers=warehouse_headers,
    )
    assert assign.status_code == 200
    assigned_phone = next(i for i in assign.json()["items"] if i["id"] == phone_order_item["id"])
    assert assigned_phone["serials"][0]["serial_value"] == "IMEI-990011223344551"

    # Now packing -> shipping -> delivering succeeds
    for next_status in ("packed", "shipped", "delivered"):
        st = client.post(
            f"/api/v1/admin/orders/{order['id']}/status",
            json={"status": next_status},
            headers=warehouse_headers,
        )
        assert st.status_code == 200
        assert st.json()["status"] == next_status

    # Collect COD cash (idempotent)
    payment_id = order["payments"][0]["id"]
    collect = client.post(
        f"/api/v1/admin/payments/{payment_id}/collect-cod",
        json={"reference": "CASH-REC-001", "note": "Collected by delivery agent"},
        headers={**admin_headers, "Idempotency-Key": "cod-collect-1"},
    )
    assert collect.status_code == 200
    assert collect.json()["status"] == "captured"

    # Idempotent replay of COD collection succeeds cleanly
    collect2 = client.post(
        f"/api/v1/admin/payments/{payment_id}/collect-cod",
        json={"reference": "CASH-REC-001", "note": "Collected by delivery agent"},
        headers={**admin_headers, "Idempotency-Key": "cod-collect-1"},
    )
    assert collect2.status_code == 200
    assert collect2.json()["status"] == "captured"

    # Digital goods are now unlocked!
    dig_ok = client.get(
        f"/api/v1/orders/{order['id']}/digital-goods", headers=customer_headers
    )
    assert dig_ok.status_code == 200
    assert len(dig_ok.json()) == 1
    assert dig_ok.json()[0]["delivery_meta"]["download_url"] == "https://cdn.store.test/sec-key"

    # JSON invoice includes assigned IMEI + combined 24-month warranty (12 base + 12 extended)
    inv_json = client.get(
        f"/api/v1/orders/{order['id']}/invoice", headers=customer_headers
    )
    assert inv_json.status_code == 200
    inv_data = inv_json.json()["data"]
    assert inv_data["payment_status"] == "paid"
    inv_phone = next(i for i in inv_data["items"] if i["sku"] == "VP15-256")
    assert inv_phone["serial_numbers"][0]["serial_value"] == "IMEI-990011223344551"
    assert inv_phone["warranty"] == {
        "base_months": 12,
        "extended_months": 12,
        "total_months": 24,
    }

    # Downloadable PDF invoice returns valid PDF bytes
    inv_pdf = client.get(
        f"/api/v1/orders/{order['id']}/invoice/pdf", headers=customer_headers
    )
    assert inv_pdf.status_code == 200
    assert inv_pdf.headers["content-type"] == "application/pdf"
    assert inv_pdf.content.startswith(b"%PDF-")
    assert len(inv_pdf.content) > 500

    # Partial then remaining manual refund
    ref1 = client.post(
        f"/api/v1/admin/payments/{payment_id}/refund",
        json={"amount_minor": 100000, "reason": "Goodwill adjustment"},
        headers={**admin_headers, "Idempotency-Key": "refund-1"},
    )
    assert ref1.status_code == 200
    assert ref1.json()["status"] == "partially_refunded"

    # Over-refund blocked
    over = client.post(
        f"/api/v1/admin/payments/{payment_id}/refund",
        json={"amount_minor": 99999999, "reason": "Too much"},
        headers=admin_headers,
    )
    assert over.status_code == 400
    assert over.json()["error"]["code"] == "REFUND_EXCEEDS_REMAINING"


def test_cod_rules_open_order_cap_customer_block_and_serial_uniqueness(
    client: TestClient,
    admin_headers,
    warehouse_headers,
    customer_user,
    customer_headers,
):
    setup = _setup_store_for_checkout(client, admin_headers)
    metro_addr = _create_address(client, customer_headers, postal_code="560001")
    remote_addr = _create_address(client, customer_headers, postal_code="744101", state="AN")

    # 1. Non-COD zone rejected
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": setup["phone_vid"], "quantity": 1},
        headers=customer_headers,
    )
    no_cod = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": remote_addr["id"],
            "shipping_rate_id": setup["remote_rate_id"],
            "payment_provider": "cod",
        },
        headers=customer_headers,
    )
    assert no_cod.status_code == 400
    assert no_cod.json()["error"]["code"] == "COD_NOT_SERVICEABLE"

    # 2. Place 2 open unpaid COD orders (reaches cap = 2)
    o1 = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": metro_addr["id"],
            "shipping_rate_id": setup["metro_rate_id"],
            "payment_provider": "cod",
        },
        headers=customer_headers,
    )
    assert o1.status_code == 201
    order1 = o1.json()

    client.post(
        "/api/v1/cart/items",
        json={"variant_id": setup["phone_vid"], "quantity": 1},
        headers=customer_headers,
    )
    o2 = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": metro_addr["id"],
            "shipping_rate_id": setup["metro_rate_id"],
            "payment_provider": "cod",
        },
        headers=customer_headers,
    )
    assert o2.status_code == 201
    order2 = o2.json()

    # 3rd open unpaid COD order is blocked by cap!
    client.post(
        "/api/v1/cart/items",
        json={"variant_id": setup["phone_vid"], "quantity": 1},
        headers=customer_headers,
    )
    o3_capped = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": metro_addr["id"],
            "shipping_rate_id": setup["metro_rate_id"],
            "payment_provider": "cod",
        },
        headers=customer_headers,
    )
    assert o3_capped.status_code == 400
    assert o3_capped.json()["error"]["code"] == "COD_OPEN_ORDERS_LIMIT_REACHED"

    # 3. Assign IMEI to order1, verify same IMEI CANNOT be assigned to order2
    item1_id = order1["items"][0]["id"]
    item2_id = order2["items"][0]["id"]
    assert (
        client.post(
            f"/api/v1/admin/orders/{order1['id']}/items/{item1_id}/serials",
            json={"serial_values": ["IMEI-990011223344551"]},
            headers=warehouse_headers,
        ).status_code
        == 200
    )
    dup_serial = client.post(
        f"/api/v1/admin/orders/{order2['id']}/items/{item2_id}/serials",
        json={"serial_values": ["IMEI-990011223344551"]},
        headers=warehouse_headers,
    )
    assert dup_serial.status_code == 409
    assert dup_serial.json()["error"]["code"] in {
        "SERIAL_NOT_AVAILABLE",
        "SERIAL_ALREADY_ASSIGNED",
    }

    # 4. Cancelling order1 restores stock (+1), voids COD, and releases IMEI back to in_stock
    cancelled = client.post(
        f"/api/v1/orders/{order1['id']}/cancel",
        json={"reason": "Customer changed mind"},
        headers=customer_headers,
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "cancelled"
    assert cancelled.json()["payment_status"] == "voided"
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 2

    # Released IMEI can now be assigned to order2!
    reassign = client.post(
        f"/api/v1/admin/orders/{order2['id']}/items/{item2_id}/serials",
        json={"serial_values": ["IMEI-990011223344551"]},
        headers=warehouse_headers,
    )
    assert reassign.status_code == 200

    # 5. Admin blocks COD for this customer -> 3rd checkout is rejected even though cap now allows it
    client.patch(
        f"/api/v1/admin/customers/{customer_user.id}/cod-block",
        json={"cod_blocked": True, "reason": "Fraud risk"},
        headers=admin_headers,
    )
    blocked = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": metro_addr["id"],
            "shipping_rate_id": setup["metro_rate_id"],
            "payment_provider": "cod",
        },
        headers=customer_headers,
    )
    assert blocked.status_code == 403
    assert blocked.json()["error"]["code"] == "COD_BLOCKED_FOR_CUSTOMER"
