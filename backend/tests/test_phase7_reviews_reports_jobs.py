from __future__ import annotations

from fastapi.testclient import TestClient

from app.adapters.notifications import (
    ConsoleEmailAdapter,
    ConsoleSmsAdapter,
    set_email_adapter,
    set_sms_adapter,
)
from tests.conftest import bearer_headers
from tests.test_phase5_orders_cod import _create_address, _setup_store_for_checkout
from tests.test_phase6_fulfillment_warranties import _place_pack_and_ship_phone


def test_verified_purchase_reviews_and_moderation(
    client: TestClient,
    admin_headers,
    warehouse_headers,
    support_headers,
    customer_headers,
    make_user,
):
    setup = _setup_store_for_checkout(client, admin_headers)
    addr = _create_address(client, customer_headers)

    # Fetch phone product_id
    products = client.get("/api/v1/catalog/products?q=VP15-256").json()["items"]
    phone_product_id = products[0]["id"]

    # Non-buyer cannot submit a review
    non_buyer = make_user("nonbuyer@store.test", roles=["customer"])
    non_buyer_headers = bearer_headers(non_buyer)
    denied = client.post(
        f"/api/v1/catalog/products/{phone_product_id}/reviews",
        json={"rating": 5, "title": "Fake", "body": "Never bought it"},
        headers=non_buyer_headers,
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "VERIFIED_PURCHASE_REQUIRED"

    # Customer buys and receives the phone
    order, ship = _place_pack_and_ship_phone(
        client,
        customer_headers=customer_headers,
        warehouse_headers=warehouse_headers,
        addr_id=addr["id"],
        rate_id=setup["metro_rate_id"],
        phone_vid=setup["phone_vid"],
        serial_value="IMEI-990011223344551",
    )

    # Still blocked BEFORE delivery
    before_del = client.post(
        f"/api/v1/catalog/products/{phone_product_id}/reviews",
        json={"rating": 5, "title": "Early"},
        headers=customer_headers,
    )
    assert before_del.status_code == 403

    # Mark delivered
    client.patch(
        f"/api/v1/admin/shipments/{ship['id']}/status",
        json={"status": "delivered"},
        headers=warehouse_headers,
    )

    # Verified buyer submits review
    rev = client.post(
        f"/api/v1/catalog/products/{phone_product_id}/reviews",
        json={"rating": 5, "title": "Excellent battery", "body": "Lasts 2 days easily!"},
        headers=customer_headers,
    )
    assert rev.status_code == 201
    r_data = rev.json()
    assert r_data["is_verified_purchase"] is True

    # Duplicate review by same user rejected
    dup = client.post(
        f"/api/v1/catalog/products/{phone_product_id}/reviews",
        json={"rating": 4, "title": "Second try"},
        headers=customer_headers,
    )
    assert dup.status_code == 409

    # Public product reviews endpoint returns average rating
    pub = client.get(f"/api/v1/catalog/products/{phone_product_id}/reviews").json()
    assert pub["review_count"] == 1
    assert pub["average_rating"] == 5.0

    # Support hides review -> public listing now shows 0
    mod = client.patch(
        f"/api/v1/admin/reviews/{r_data['id']}",
        json={"status": "hidden"},
        headers=support_headers,
    )
    assert mod.status_code == 200
    assert client.get(f"/api/v1/catalog/products/{phone_product_id}/reviews").json()["review_count"] == 0


def test_sales_report_and_pg_notification_job_queue_worker(
    client: TestClient,
    admin_headers,
    warehouse_headers,
    customer_headers,
):
    setup = _setup_store_for_checkout(client, admin_headers)
    # Give customer a phone number so SMS notifications also fire
    client.patch(
        "/api/v1/customers/me/profile",
        json={"phone": "+919900112233"},
        headers=customer_headers,
    )
    addr = _create_address(client, customer_headers)

    email_spy = ConsoleEmailAdapter()
    sms_spy = ConsoleSmsAdapter()
    set_email_adapter(email_spy)
    set_sms_adapter(sms_spy)
    try:
        # Order 1: delivered + COD collected
        order1, ship1 = _place_pack_and_ship_phone(
            client,
            customer_headers=customer_headers,
            warehouse_headers=warehouse_headers,
            addr_id=addr["id"],
            rate_id=setup["metro_rate_id"],
            phone_vid=setup["phone_vid"],
            serial_value="IMEI-990011223344551",
        )
        client.patch(
            f"/api/v1/admin/shipments/{ship1['id']}/status",
            json={"status": "delivered"},
            headers=warehouse_headers,
        )
        client.post(
            f"/api/v1/admin/payments/{order1['payments'][0]['id']}/collect-cod",
            json={"reference": "CASH-99"},
            headers=admin_headers,
        )

        # Order 2: refused COD delivery
        _, ship2 = _place_pack_and_ship_phone(
            client,
            customer_headers=customer_headers,
            warehouse_headers=warehouse_headers,
            addr_id=addr["id"],
            rate_id=setup["metro_rate_id"],
            phone_vid=setup["phone_vid"],
            serial_value="IMEI-990011223344552",
        )
        client.patch(
            f"/api/v1/admin/shipments/{ship2['id']}/status",
            json={"status": "refused", "refusal_reason": "Unavailable"},
            headers=warehouse_headers,
        )

        # Verify background notification jobs were enqueued in Postgres
        pending_jobs = client.get("/api/v1/admin/jobs?status=pending", headers=admin_headers).json()
        job_types = {j["job_type"] for j in pending_jobs["items"]}
        assert "notify:order.created" in job_types
        assert "notify:shipping.shipped" in job_types
        assert "notify:shipping.delivered" in job_types
        assert "notify:warranty.activated" in job_types
        assert "notify:payment.collected" in job_types
        assert "notify:shipping.refused" in job_types

        # Drain queue via worker endpoint -> delivers email & SMS via adapters
        run_res = client.post("/api/v1/admin/jobs/process?batch_size=50", headers=admin_headers)
        assert run_res.status_code == 200
        stats = run_res.json()
        assert stats["processed"] >= 6
        assert stats["failed"] == 0
        assert len(email_spy.sent) >= 6
        assert len(sms_spy.sent) >= 5

        # Sales report aggregates revenue, COD collected, refused count, top SKUs
        report = client.get("/api/v1/admin/reports/sales", headers=admin_headers)
        assert report.status_code == 200
        rep = report.json()
        assert rep["currency_code"] == "INR"
        assert rep["total_orders"] == 2
        assert rep["refused_orders_count"] == 1
        assert rep["gross_sales_minor"] == order1["total_minor"]
        assert rep["cod_collected_minor"] == order1["total_minor"]
        assert rep["net_revenue_minor"] == order1["total_minor"]
        assert rep["top_skus"][0]["sku"] == "VP15-256"
        assert rep["top_skus"][0]["units_sold"] == 1
    finally:
        set_email_adapter(None)
        set_sms_adapter(None)
