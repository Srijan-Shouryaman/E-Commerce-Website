from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.adapters.notifications import ConsoleEmailAdapter, set_email_adapter
from scripts.seed_electronics import seed_electronics


def test_electronics_seed_is_idempotent_and_complete(db: Session, client: TestClient):
    first = seed_electronics(db, with_demo_users=True)
    second = seed_electronics(db, with_demo_users=True)
    assert first == second

    cats = client.get("/api/v1/catalog/categories").json()
    slugs = {c["slug"] for c in cats}
    assert {"smartphones", "laptops", "televisions", "audio", "accessories", "services"}.issubset(
        slugs
    )

    pub_settings = client.get("/api/v1/settings").json()
    assert pub_settings["currency_code"] == "INR"
    assert pub_settings["cod_enabled"] is True


def test_openapi_schema_generates_cleanly(client: TestClient):
    res = client.get("/openapi.json")
    assert res.status_code == 200
    spec = res.json()
    assert spec["openapi"].startswith("3.")
    paths = spec["paths"]
    for expected in (
        "/api/v1/catalog/products",
        "/api/v1/catalog/compare",
        "/api/v1/cart/merge",
        "/api/v1/orders/checkout",
        "/api/v1/orders/{order_id}/invoice/pdf",
        "/api/v1/warranties/lookup",
        "/api/v1/returns",
        "/api/v1/admin/reports/sales",
    ):
        assert expected in paths


def test_complete_end_to_end_electronics_cod_journey(db: Session, client: TestClient):
    """End-to-end: browse -> compare -> guest cart + addon -> login/merge -> COD checkout ->
    assign IMEI at pack -> ship -> deliver -> collect cash -> invoice JSON/PDF -> warranty ->
    return -> refund -> notification queue."""
    seed_electronics(db, with_demo_users=True)

    email_spy = ConsoleEmailAdapter()
    set_email_adapter(email_spy)
    try:
        # 1. Browse & filter smartphones (RAM >= 12 GB and 5G)
        browse = client.get(
            "/api/v1/catalog/products",
            params=[
                ("category_slug", "smartphones"),
                ("spec", "ram_gb:gte:12"),
                ("spec", "has_5g:eq:true"),
            ],
        )
        assert browse.status_code == 200
        phones = browse.json()["items"]
        assert len(phones) == 2
        phone_ids = [p["id"] for p in phones]

        # 2. Side-by-side comparison within smartphones category
        cmp_res = client.get(
            "/api/v1/catalog/compare",
            params=[("product_ids", phone_ids[0]), ("product_ids", phone_ids[1])],
        )
        assert cmp_res.status_code == 200
        assert cmp_res.json()["category"]["slug"] == "smartphones"
        assert any(s["code"] == "ram_gb" and s["differs"] for s in cmp_res.json()["specs"])

        # Inspect OnePlus 13 detail (price ₹76,999, well within ₹1,50,000 COD cap)
        op_detail = client.get("/api/v1/catalog/products/oneplus-13-5g").json()
        op_variant_id = op_detail["variants"][0]["id"]
        ext_warranty_addon = next(
            a for a in op_detail["addons"] if a["service_kind"] == "extended_warranty"
        )
        ext_variant_id = ext_warranty_addon["default_variant_id"]

        # 3. Guest builds cart with phone + 1-year extended warranty add-on + coupon
        g1 = client.post(
            "/api/v1/cart/items", json={"variant_id": op_variant_id, "quantity": 1}
        )
        assert g1.status_code == 201
        guest_token = g1.headers["X-Cart-Token"]
        phone_line_id = g1.json()["items"][0]["id"]

        g2 = client.post(
            "/api/v1/cart/items",
            json={
                "variant_id": ext_variant_id,
                "quantity": 1,
                "parent_cart_item_id": phone_line_id,
            },
            headers={"X-Cart-Token": guest_token},
        )
        assert g2.status_code == 201

        g_coupon = client.post(
            "/api/v1/cart/coupon",
            json={"code": "FESTIVE2000"},
            headers={"X-Cart-Token": guest_token},
        )
        assert g_coupon.status_code == 200
        assert g_coupon.json()["quote"]["discount_minor"] == 200000

        # 4. Customer logs in and merges guest cart
        cust_login = client.post(
            "/api/v1/auth/login",
            data={"username": "customer@electrostore.in", "password": "Customer123!"},
        ).json()
        cust_headers = {"Authorization": f"Bearer {cust_login['access_token']}"}

        merged = client.post(
            "/api/v1/cart/merge",
            json={"guest_token": guest_token},
            headers=cust_headers,
        )
        assert merged.status_code == 200
        assert merged.json()["coupon_code"] == "FESTIVE2000"

        # Fetch customer's seeded Bengaluru address & quote shipping options
        addrs = client.get("/api/v1/customers/me/addresses", headers=cust_headers).json()
        addr = addrs[0]
        ship_opts = client.get(
            "/api/v1/shipping/options",
            params={
                "country_code": addr["country_code"],
                "state": addr["state"],
                "postal_code": addr["postal_code"],
                "order_subtotal_minor": merged.json()["quote"]["subtotal_minor"],
            },
        ).json()
        std_rate = next(o for o in ship_opts if o["carrier_code"] == "standard")
        assert std_rate["cod_supported"] is True

        # 5. Idempotent COD checkout
        order_res = client.post(
            "/api/v1/orders/checkout",
            json={
                "shipping_address_id": addr["id"],
                "shipping_rate_id": std_rate["rate_id"],
                "payment_provider": "cod",
            },
            headers={**cust_headers, "Idempotency-Key": "e2e-order-1"},
        )
        assert order_res.status_code == 201
        order = order_res.json()
        assert order["payment_status"] == "pending_cod"
        assert order["discount_minor"] == 200000

        # 6. Warehouse staff logs in, assigns IMEI at packing, packs & ships
        wh_login = client.post(
            "/api/v1/auth/login",
            data={"username": "warehouse@electrostore.in", "password": "Warehouse123!"},
        ).json()
        wh_headers = {"Authorization": f"Bearer {wh_login['access_token']}"}

        phone_order_item = next(i for i in order["items"] if i["sku_snapshot"] == "OP13-16-512")
        assert (
            client.post(
                f"/api/v1/admin/orders/{order['id']}/items/{phone_order_item['id']}/serials",
                json={"serial_values": ["IMEI864201234560001"]},
                headers=wh_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/admin/orders/{order['id']}/status",
                json={"status": "packed"},
                headers=wh_headers,
            ).status_code
            == 200
        )
        shipment = client.post(
            f"/api/v1/admin/orders/{order['id']}/shipments",
            json={"note": "Dispatched from Bengaluru hub"},
            headers=wh_headers,
        ).json()

        # 7. Deliver shipment -> activates 24-month warranty (12 base + 12 extended)
        assert (
            client.patch(
                f"/api/v1/admin/shipments/{shipment['id']}/status",
                json={"status": "delivered", "location": "Bengaluru"},
                headers=wh_headers,
            ).status_code
            == 200
        )

        # 8. Admin collects COD cash
        adm_login = client.post(
            "/api/v1/auth/login",
            data={"username": "admin@electrostore.in", "password": "Admin1234!"},
        ).json()
        adm_headers = {"Authorization": f"Bearer {adm_login['access_token']}"}

        payment_id = order["payments"][0]["id"]
        coll = client.post(
            f"/api/v1/admin/payments/{payment_id}/collect-cod",
            json={"reference": "COD-RECEIPT-777"},
            headers={**adm_headers, "Idempotency-Key": "e2e-collect-1"},
        )
        assert coll.status_code == 200
        assert coll.json()["status"] == "captured"

        # 9. Verify JSON + PDF invoices & warranty lookup
        inv_json = client.get(f"/api/v1/orders/{order['id']}/invoice", headers=cust_headers).json()
        inv_phone = next(i for i in inv_json["data"]["items"] if i["sku"] == "OP13-16-512")
        assert inv_phone["serial_numbers"][0]["serial_value"] == "IMEI864201234560001"
        assert inv_phone["warranty"]["total_months"] == 24

        inv_pdf = client.get(f"/api/v1/orders/{order['id']}/invoice/pdf", headers=cust_headers)
        assert inv_pdf.status_code == 200
        assert inv_pdf.content.startswith(b"%PDF-")

        war = client.get(
            "/api/v1/warranties/lookup", params={"serial_value": "IMEI864201234560001"}
        ).json()
        assert len(war) == 1
        assert war[0]["total_months"] == 24

        # 10. Customer returns phone (unopened, serial verified) -> inspect -> complete -> refund
        ret = client.post(
            "/api/v1/returns",
            json={
                "order_id": order["id"],
                "return_type": "refund",
                "reason": "Sealed box return",
                "items": [
                    {
                        "order_item_id": phone_order_item["id"],
                        "quantity": 1,
                        "serial_value": "IMEI864201234560001",
                        "reported_condition": "unopened",
                    }
                ],
            },
            headers=cust_headers,
        ).json()
        assert (
            client.post(
                f"/api/v1/admin/returns/{ret['id']}/decision",
                json={"approve": True},
                headers=wh_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                f"/api/v1/admin/returns/{ret['id']}/inspect",
                json={
                    "items": [
                        {
                            "return_item_id": ret["items"][0]["id"],
                            "inspected_condition": "unopened",
                            "restock_decision": "restock",
                        }
                    ]
                },
                headers=wh_headers,
            ).status_code
            == 200
        )
        comp = client.post(
            f"/api/v1/admin/returns/{ret['id']}/complete",
            json={"issue_refund": True, "refund_reference": "NEFT-REF-900"},
            headers=adm_headers,
        )
        assert comp.status_code == 200
        assert comp.json()["status"] == "completed"

        # 11. Drain notification queue and confirm emails dispatched
        drained = client.post("/api/v1/admin/jobs/process?batch_size=50", headers=adm_headers).json()
        assert drained["processed"] >= 5
        assert drained["failed"] == 0
        assert len(email_spy.sent) >= 5
    finally:
        set_email_adapter(None)
