from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.models.fulfillment import Shipment
from tests.test_phase5_orders_cod import _create_address, _setup_store_for_checkout


def _place_pack_and_ship_phone(
    client: TestClient,
    *,
    customer_headers: dict[str, str],
    warehouse_headers: dict[str, str],
    addr_id: int,
    rate_id: int,
    phone_vid: int,
    serial_value: str,
    ext_vid: int | None = None,
) -> tuple[dict, dict]:
    c1 = client.post(
        "/api/v1/cart/items",
        json={"variant_id": phone_vid, "quantity": 1},
        headers=customer_headers,
    ).json()
    parent_id = c1["items"][0]["id"]
    if ext_vid is not None:
        client.post(
            "/api/v1/cart/items",
            json={"variant_id": ext_vid, "quantity": 1, "parent_cart_item_id": parent_id},
            headers=customer_headers,
        )

    order = client.post(
        "/api/v1/orders/checkout",
        json={
            "shipping_address_id": addr_id,
            "shipping_rate_id": rate_id,
            "payment_provider": "cod",
        },
        headers=customer_headers,
    ).json()
    phone_item = next(i for i in order["items"] if i["sku_snapshot"] == "VP15-256")

    # Assign serial at packing & pack
    assert (
        client.post(
            f"/api/v1/admin/orders/{order['id']}/items/{phone_item['id']}/serials",
            json={"serial_values": [serial_value]},
            headers=warehouse_headers,
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/v1/admin/orders/{order['id']}/status",
            json={"status": "packed"},
            headers=warehouse_headers,
        ).status_code
        == 200
    )

    # Create shipment
    ship = client.post(
        f"/api/v1/admin/orders/{order['id']}/shipments",
        json={"note": "Handed to courier"},
        headers=warehouse_headers,
    )
    assert ship.status_code == 201
    return order, ship.json()


def test_refused_cod_delivery_restores_stock_releases_serial_and_voids_payment(
    client: TestClient, admin_headers, warehouse_headers, customer_headers
):
    setup = _setup_store_for_checkout(client, admin_headers)
    addr = _create_address(client, customer_headers)

    order, ship = _place_pack_and_ship_phone(
        client,
        customer_headers=customer_headers,
        warehouse_headers=warehouse_headers,
        addr_id=addr["id"],
        rate_id=setup["metro_rate_id"],
        phone_vid=setup["phone_vid"],
        serial_value="IMEI-990011223344551",
    )
    # Stock dropped from 3 -> 2
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 2

    # Customer refuses COD delivery at doorstep
    refused = client.patch(
        f"/api/v1/admin/shipments/{ship['id']}/status",
        json={"status": "refused", "refusal_reason": "Customer declined COD"},
        headers=warehouse_headers,
    )
    assert refused.status_code == 200
    assert refused.json()["status"] == "refused"

    # Order is refused, COD payment is voided, stock restored to 3, serial back to in_stock
    refreshed_order = client.get(
        f"/api/v1/orders/{order['id']}", headers=customer_headers
    ).json()
    assert refreshed_order["status"] == "refused"
    assert refreshed_order["payment_status"] == "voided"
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 3

    serials = client.get(
        "/api/v1/admin/inventory/serials?q=IMEI-990011223344551", headers=warehouse_headers
    ).json()
    assert serials["items"][0]["status"] == "in_stock"


def test_delivery_activates_combined_warranty_lookup_and_claim_replacement(
    client: TestClient, admin_headers, warehouse_headers, support_headers, customer_headers
):
    setup = _setup_store_for_checkout(client, admin_headers)
    addr = _create_address(client, customer_headers)

    order, ship = _place_pack_and_ship_phone(
        client,
        customer_headers=customer_headers,
        warehouse_headers=warehouse_headers,
        addr_id=addr["id"],
        rate_id=setup["metro_rate_id"],
        phone_vid=setup["phone_vid"],
        ext_vid=setup["ext_vid"],
        serial_value="IMEI-990011223344551",
    )

    # Deliver shipment -> activates 24-month warranty (12 base + 12 extended)
    delivered = client.patch(
        f"/api/v1/admin/shipments/{ship['id']}/status",
        json={"status": "delivered", "location": "Bengaluru"},
        headers=warehouse_headers,
    )
    assert delivered.status_code == 200

    # Lookup warranty by IMEI
    lookup = client.get(
        "/api/v1/warranties/lookup", params={"serial_value": "IMEI-990011223344551"}
    )
    assert lookup.status_code == 200
    warranties = lookup.json()
    assert len(warranties) == 1
    w = warranties[0]
    assert w["base_months"] == 12
    assert w["extended_months"] == 12
    assert w["total_months"] == 24
    assert w["is_currently_valid"] is True
    assert w["days_remaining"] > 700

    # Customer files a warranty claim
    claim_res = client.post(
        "/api/v1/warranties/claims",
        json={"warranty_id": w["id"], "issue_description": "Screen flickers intermittently"},
        headers=customer_headers,
    )
    assert claim_res.status_code == 201
    claim = claim_res.json()
    assert claim["status"] == "submitted"

    # Support replaces unit with spare IMEI-990011223344552
    upd = client.patch(
        f"/api/v1/admin/warranties/claims/{claim['id']}",
        json={
            "status": "replaced",
            "resolution_notes": "Replaced under warranty",
            "replacement_serial_value": "IMEI-990011223344552",
        },
        headers=support_headers,
    )
    assert upd.status_code == 200
    assert upd.json()["status"] == "replaced"
    assert upd.json()["replacement_serial_id"] is not None

    # Old IMEI is now defective; warranty now resolves under replacement IMEI
    old_sn = client.get(
        "/api/v1/admin/inventory/serials?q=IMEI-990011223344551", headers=warehouse_headers
    ).json()["items"][0]
    assert old_sn["status"] == "defective"

    new_lookup = client.get(
        "/api/v1/warranties/lookup", params={"serial_value": "IMEI-990011223344552"}
    ).json()
    assert len(new_lookup) == 1
    assert new_lookup[0]["id"] == w["id"]


def test_returns_window_serial_verification_condition_refund_and_replacement(
    client: TestClient,
    db: Session,
    admin_headers,
    warehouse_headers,
    customer_headers,
):
    setup = _setup_store_for_checkout(client, admin_headers)
    addr = _create_address(client, customer_headers)

    # Order 1: deliver, collect COD, test wrong serial, then unopened return + restock + refund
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
        json={"reference": "COD-1"},
        headers=admin_headers,
    )
    phone_item1 = order1["items"][0]

    # Wrong serial rejected
    wrong_sn = client.post(
        "/api/v1/returns",
        json={
            "order_id": order1["id"],
            "return_type": "refund",
            "reason": "Unopened box",
            "items": [
                {
                    "order_item_id": phone_item1["id"],
                    "quantity": 1,
                    "serial_value": "IMEI-990011223344552",
                    "reported_condition": "unopened",
                }
            ],
        },
        headers=customer_headers,
    )
    assert wrong_sn.status_code == 400
    assert wrong_sn.json()["error"]["code"] == "SERIAL_NOT_ON_ORDER_ITEM"

    # Correct serial accepted -> approve -> inspect (unopened -> restock) -> complete (manual refund)
    ret1 = client.post(
        "/api/v1/returns",
        json={
            "order_id": order1["id"],
            "return_type": "refund",
            "reason": "Changed mind, still sealed",
            "items": [
                {
                    "order_item_id": phone_item1["id"],
                    "quantity": 1,
                    "serial_value": "IMEI-990011223344551",
                    "reported_condition": "unopened",
                }
            ],
        },
        headers=customer_headers,
    )
    assert ret1.status_code == 201
    r1 = ret1.json()
    assert r1["refund_amount_minor"] == 4000000

    assert (
        client.post(
            f"/api/v1/admin/returns/{r1['id']}/decision",
            json={"approve": True},
            headers=warehouse_headers,
        ).status_code
        == 200
    )
    insp1 = client.post(
        f"/api/v1/admin/returns/{r1['id']}/inspect",
        json={
            "items": [
                {
                    "return_item_id": r1["items"][0]["id"],
                    "inspected_condition": "unopened",
                    "restock_decision": "restock",
                }
            ]
        },
        headers=warehouse_headers,
    )
    assert insp1.status_code == 200
    # Restocked back to 3, serial back to in_stock, warranty voided
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 3
    w_after = client.get(
        "/api/v1/warranties/lookup", params={"order_number": order1["order_number"]}
    ).json()
    assert w_after[0]["status"] == "voided"

    comp1 = client.post(
        f"/api/v1/admin/returns/{r1['id']}/complete",
        json={"issue_refund": True, "refund_reference": "UPI-REF-101"},
        headers=admin_headers,
    )
    assert comp1.status_code == 200
    assert comp1.json()["status"] == "completed"
    o1_final = client.get(f"/api/v1/orders/{order1['id']}", headers=customer_headers).json()
    assert o1_final["status"] == "returned"
    assert o1_final["payment_status"] in {"partially_refunded", "refunded"}

    # Order 2: defective replacement return (serial marked defective, NOT restocked, replacement order created)
    order2, ship2 = _place_pack_and_ship_phone(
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
        json={"status": "delivered"},
        headers=warehouse_headers,
    )

    ret2 = client.post(
        "/api/v1/returns",
        json={
            "order_id": order2["id"],
            "return_type": "replacement",
            "reason": "Speaker dead on arrival",
            "items": [
                {
                    "order_item_id": order2["items"][0]["id"],
                    "quantity": 1,
                    "serial_value": "IMEI-990011223344552",
                    "reported_condition": "defective",
                }
            ],
        },
        headers=customer_headers,
    ).json()
    client.post(
        f"/api/v1/admin/returns/{ret2['id']}/decision",
        json={"approve": True},
        headers=warehouse_headers,
    )
    client.post(
        f"/api/v1/admin/returns/{ret2['id']}/inspect",
        json={
            "items": [
                {
                    "return_item_id": ret2["items"][0]["id"],
                    "inspected_condition": "defective",
                    "restock_decision": "mark_defective",
                }
            ]
        },
        headers=warehouse_headers,
    )
    # Defective unit was NOT restocked (still 2 on_hand)
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 2

    comp2 = client.post(
        f"/api/v1/admin/returns/{ret2['id']}/complete",
        json={},
        headers=warehouse_headers,
    )
    assert comp2.status_code == 200
    assert comp2.json()["replacement_order_id"] is not None
    # Replacement order committed 1 unit of stock (2 -> 1)
    assert client.get(f"/api/v1/inventory/variants/{setup['phone_vid']}").json()["on_hand"] == 1

    # Order 3: expired return window (>7 days after delivery) rejected!
    order3, ship3 = _place_pack_and_ship_phone(
        client,
        customer_headers=customer_headers,
        warehouse_headers=warehouse_headers,
        addr_id=addr["id"],
        rate_id=setup["metro_rate_id"],
        phone_vid=setup["phone_vid"],
        serial_value="IMEI-990011223344553",
    )
    client.patch(
        f"/api/v1/admin/shipments/{ship3['id']}/status",
        json={"status": "delivered"},
        headers=warehouse_headers,
    )
    s3_row = db.get(Shipment, ship3["id"])
    assert s3_row is not None
    s3_row.delivered_at = datetime.now(timezone.utc) - timedelta(days=15)
    db.commit()

    late_ret = client.post(
        "/api/v1/returns",
        json={
            "order_id": order3["id"],
            "return_type": "refund",
            "reason": "Too late",
            "items": [
                {
                    "order_item_id": order3["items"][0]["id"],
                    "quantity": 1,
                    "serial_value": "IMEI-990011223344553",
                    "reported_condition": "opened",
                }
            ],
        },
        headers=customer_headers,
    )
    assert late_ret.status_code == 400
    assert late_ret.json()["error"]["code"] == "RETURN_WINDOW_EXPIRED"
