from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.core.errors import AppError
from app.models.inventory import StockReservation
from app.services import inventory_service


def _create_phone_variant(client: TestClient, admin_headers: dict[str, str]) -> int:
    cat = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Phones", "slug": "phones"},
        headers=admin_headers,
    ).json()
    prod = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "TestPhone Z",
            "category_id": cat["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 12,
            "return_window_days": 7,
            "variants": [
                {"sku": "PHONE-Z-128", "title": "128GB Black", "price_minor": 3500000}
            ],
        },
        headers=admin_headers,
    ).json()
    return prod["variants"][0]["id"]


def test_stock_adjustments_low_stock_alert_and_rbac(
    client: TestClient, admin_headers, warehouse_headers, customer_headers
):
    variant_id = _create_phone_variant(client, admin_headers)

    # Customer cannot adjust stock
    denied = client.post(
        f"/api/v1/admin/inventory/variants/{variant_id}/adjust",
        json={"delta": 10, "reason": "restock"},
        headers=customer_headers,
    )
    assert denied.status_code == 403

    triggered: list[int] = []
    inventory_service.set_low_stock_callback(lambda _db, item: triggered.append(item.variant_id))
    try:
        # Warehouse restocks 4 units with threshold 5 -> triggers low stock
        res = client.post(
            f"/api/v1/admin/inventory/variants/{variant_id}/adjust",
            json={"delta": 4, "reason": "restock", "low_stock_threshold": 5, "note": "Initial batch"},
            headers=warehouse_headers,
        )
        assert res.status_code == 200
        inv = res.json()
        assert inv["on_hand"] == 4
        assert inv["available"] == 4
        assert inv["is_low_stock"] is True
        assert triggered == [variant_id]
    finally:
        inventory_service.set_low_stock_callback(None)

    # Cannot reduce below zero
    bad = client.post(
        f"/api/v1/admin/inventory/variants/{variant_id}/adjust",
        json={"delta": -10, "reason": "damage"},
        headers=warehouse_headers,
    )
    assert bad.status_code == 409
    assert bad.json()["error"]["code"] == "INSUFFICIENT_STOCK"

    # Low stock report lists the variant
    low = client.get("/api/v1/admin/inventory/low-stock", headers=warehouse_headers)
    assert low.status_code == 200
    assert low.json()["total"] == 1
    assert low.json()["items"][0]["variant_id"] == variant_id

    # Adjustments ledger records restock
    adj = client.get(
        f"/api/v1/admin/inventory/adjustments?variant_id={variant_id}",
        headers=warehouse_headers,
    )
    assert adj.status_code == 200
    assert adj.json()["total"] == 1
    assert adj.json()["items"][0]["delta"] == 4


def test_serial_registration_normalization_uniqueness_and_status(
    client: TestClient, admin_headers, warehouse_headers
):
    variant_id = _create_phone_variant(client, admin_headers)

    res = client.post(
        f"/api/v1/admin/inventory/variants/{variant_id}/serials",
        json={
            "sync_stock": True,
            "items": [
                {"serial_value": " imei-111111111111111 ", "serial_type": "imei"},
                {"serial_value": "imei-222222222222222", "serial_type": "imei"},
            ],
        },
        headers=warehouse_headers,
    )
    assert res.status_code == 201
    serials = res.json()
    assert [s["serial_value"] for s in serials] == [
        "IMEI-111111111111111",
        "IMEI-222222222222222",
    ]

    # Stock synced automatically to 2
    avail = client.get(f"/api/v1/inventory/variants/{variant_id}").json()
    assert avail["on_hand"] == 2
    assert avail["available"] == 2

    # Duplicate serial (case-insensitive) rejected
    dup = client.post(
        f"/api/v1/admin/inventory/variants/{variant_id}/serials",
        json={
            "sync_stock": False,
            "items": [{"serial_value": "IMEI-111111111111111", "serial_type": "imei"}],
        },
        headers=warehouse_headers,
    )
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "SERIAL_ALREADY_EXISTS"

    # Update serial status to defective
    upd = client.patch(
        f"/api/v1/admin/inventory/serials/{serials[1]['id']}",
        json={"status": "defective", "notes": "Dead pixel during QC"},
        headers=warehouse_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "defective"


def test_checkout_reservation_expires_but_committed_order_stock_never_expires(
    client: TestClient, db: Session, admin_headers, warehouse_headers, customer_user
):
    variant_id = _create_phone_variant(client, admin_headers)
    client.post(
        f"/api/v1/admin/inventory/variants/{variant_id}/adjust",
        json={"delta": 3, "reason": "restock"},
        headers=warehouse_headers,
    )

    # Checkout hold for 2 units succeeds
    r1 = client.post(
        "/api/v1/inventory/reservations",
        json={
            "hold_token": "hold-checkout-1",
            "items": [{"variant_id": variant_id, "quantity": 2}],
            "ttl_minutes": 10,
        },
    )
    assert r1.status_code == 201

    # Another shopper trying to reserve 2 units fails (only 1 left -> overselling blocked)
    r_over = client.post(
        "/api/v1/inventory/reservations",
        json={
            "hold_token": "hold-checkout-2",
            "items": [{"variant_id": variant_id, "quantity": 2}],
        },
    )
    assert r_over.status_code == 409
    assert r_over.json()["error"]["code"] == "INSUFFICIENT_STOCK"

    # Simulate expiry of checkout hold #1
    res_row = db.get(StockReservation, r1.json()[0]["id"])
    assert res_row is not None
    res_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
    db.commit()

    exp = client.post("/api/v1/admin/inventory/reservations/expire", headers=warehouse_headers)
    assert exp.status_code == 200
    assert exp.json()["expired"] == 1

    # Stock is available again (3 on_hand, 0 reserved)
    inv_after_exp = client.get(f"/api/v1/inventory/variants/{variant_id}").json()
    assert inv_after_exp["on_hand"] == 3
    assert inv_after_exp["reserved"] == 0
    assert inv_after_exp["available"] == 3

    # Now create a fresh hold and COMMIT it as a placed order
    r2 = client.post(
        "/api/v1/inventory/reservations",
        json={
            "hold_token": "hold-cod-order",
            "items": [{"variant_id": variant_id, "quantity": 2}],
            "ttl_minutes": 5,
        },
    )
    assert r2.status_code == 201

    inventory_service.commit_stock_for_order(
        db,
        lines=[(variant_id, 2)],
        order_reference="ORD-TEST-001",
        hold_token="hold-cod-order",
        actor_user_id=customer_user.id,
    )
    db.commit()

    # Running expiration far into the future MUST NOT revert committed COD order stock
    expired_future = inventory_service.expire_stale_reservations(
        db, now=datetime.now(timezone.utc) + timedelta(days=30)
    )
    assert expired_future == 0

    inv_committed = client.get(f"/api/v1/inventory/variants/{variant_id}").json()
    assert inv_committed["on_hand"] == 1
    assert inv_committed["reserved"] == 0
    assert inv_committed["available"] == 1

    # Trying to commit 2 more fails (only 1 left)
    with pytest.raises(AppError) as exc:
        inventory_service.commit_stock_for_order(
            db, lines=[(variant_id, 2)], order_reference="ORD-TEST-002"
        )
    assert exc.value.code == "INSUFFICIENT_STOCK"
    db.rollback()

    # Restoring stock on refused delivery adds back 2 units cleanly
    inventory_service.restore_stock(
        db,
        lines=[(variant_id, 2)],
        reason="refused_delivery",
        reference_type="order",
        reference_id="ORD-TEST-001",
    )
    db.commit()
    inv_restored = client.get(f"/api/v1/inventory/variants/{variant_id}").json()
    assert inv_restored["on_hand"] == 3
    assert inv_restored["available"] == 3
