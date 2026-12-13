from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.adapters.storage import LocalStorageAdapter, set_storage_adapter


def _seed_electronics_sample(client: TestClient, admin_headers: dict[str, str]) -> dict:
    # Brands
    b_nova = client.post(
        "/api/v1/admin/catalog/brands",
        json={"name": "NovaTech"},
        headers=admin_headers,
    ).json()
    b_apex = client.post(
        "/api/v1/admin/catalog/brands",
        json={"name": "ApexMobile"},
        headers=admin_headers,
    ).json()

    # Categories (phones, laptops, accessories, services)
    c_phones = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Smartphones", "slug": "smartphones"},
        headers=admin_headers,
    ).json()
    c_laptops = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Laptops", "slug": "laptops"},
        headers=admin_headers,
    ).json()
    c_acc = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Accessories", "slug": "accessories"},
        headers=admin_headers,
    ).json()
    c_services = client.post(
        "/api/v1/admin/catalog/categories",
        json={"name": "Protection & Services", "slug": "services", "compare_enabled": False},
        headers=admin_headers,
    ).json()

    # Typed attributes
    attrs = {}
    for payload in [
        {"code": "ram_gb", "name": "RAM", "data_type": "integer", "unit": "GB"},
        {"code": "storage_gb", "name": "Storage", "data_type": "integer", "unit": "GB"},
        {"code": "screen_size_in", "name": "Screen Size", "data_type": "decimal", "unit": "inch"},
        {"code": "has_5g", "name": "5G Support", "data_type": "boolean"},
        {
            "code": "panel_type",
            "name": "Panel Type",
            "data_type": "enum",
            "allowed_values": ["IPS", "AMOLED", "OLED"],
        },
    ]:
        res = client.post(
            "/api/v1/admin/catalog/attributes", json=payload, headers=admin_headers
        )
        assert res.status_code == 201
        attrs[payload["code"]] = res.json()

    # Bind attributes to Smartphones
    bind_res = client.put(
        f"/api/v1/admin/catalog/categories/{c_phones['id']}/attributes",
        json=[
            {"attribute_id": attrs["ram_gb"]["id"], "is_required": True, "sort_order": 1},
            {"attribute_id": attrs["storage_gb"]["id"], "is_required": True, "sort_order": 2},
            {"attribute_id": attrs["screen_size_in"]["id"], "sort_order": 3},
            {"attribute_id": attrs["has_5g"]["id"], "sort_order": 4},
            {"attribute_id": attrs["panel_type"]["id"], "sort_order": 5},
        ],
        headers=admin_headers,
    )
    assert bind_res.status_code == 200

    # Two phones in INR paise
    p_phone_a = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "NovaPhone X1 Pro",
            "category_id": c_phones["id"],
            "brand_id": b_nova["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 12,
            "return_window_days": 7,
            "short_description": "Flagship 5G smartphone with AMOLED display",
            "variants": [
                {
                    "sku": "NOVA-X1-12-256",
                    "title": "12GB / 256GB Obsidian",
                    "price_minor": 6999900,
                    "weight_grams": 195,
                    "option_values": {"ram": "12GB", "storage": "256GB"},
                },
                {
                    "sku": "NOVA-X1-16-512",
                    "title": "16GB / 512GB Titanium",
                    "price_minor": 8499900,
                    "weight_grams": 198,
                    "option_values": {"ram": "16GB", "storage": "512GB"},
                },
            ],
            "attributes": [
                {"attribute_code": "ram_gb", "value": 12},
                {"attribute_code": "storage_gb", "value": 256},
                {"attribute_code": "screen_size_in", "value": "6.7"},
                {"attribute_code": "has_5g", "value": True},
                {"attribute_code": "panel_type", "value": "AMOLED"},
            ],
        },
        headers=admin_headers,
    )
    assert p_phone_a.status_code == 201

    p_phone_b = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "Apex Lite 4G",
            "category_id": c_phones["id"],
            "brand_id": b_apex["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 12,
            "return_window_days": 10,
            "variants": [
                {
                    "sku": "APEX-LITE-8-128",
                    "title": "8GB / 128GB Blue",
                    "price_minor": 1999900,
                    "weight_grams": 182,
                }
            ],
            "attributes": [
                {"attribute_code": "ram_gb", "value": 8},
                {"attribute_code": "storage_gb", "value": 128},
                {"attribute_code": "screen_size_in", "value": "6.4"},
                {"attribute_code": "has_5g", "value": False},
                {"attribute_code": "panel_type", "value": "IPS"},
            ],
        },
        headers=admin_headers,
    )
    assert p_phone_b.status_code == 201

    p_laptop = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "NovaBook 14 Ultrabook",
            "category_id": c_laptops["id"],
            "brand_id": b_nova["id"],
            "product_type": "physical",
            "requires_serial": True,
            "warranty_months": 24,
            "return_window_days": 7,
            "variants": [
                {"sku": "NOVABOOK-14-16", "title": "16GB / 512GB", "price_minor": 7999900}
            ],
            "attributes": [
                {"attribute_code": "ram_gb", "value": 16},
                {"attribute_code": "screen_size_in", "value": "14.0"},
            ],
        },
        headers=admin_headers,
    )
    assert p_laptop.status_code == 201

    # Accessory & Add-on service & Digital software
    p_charger = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "65W GaN Fast Charger",
            "category_id": c_acc["id"],
            "brand_id": b_nova["id"],
            "product_type": "physical",
            "requires_serial": False,
            "warranty_months": 6,
            "return_window_days": 7,
            "variants": [{"sku": "GAN-65W", "title": "White USB-C", "price_minor": 249900}],
        },
        headers=admin_headers,
    ).json()

    p_ext_warranty = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "1-Year Extended Warranty",
            "category_id": c_services["id"],
            "product_type": "service",
            "service_kind": "extended_warranty",
            "extra_warranty_months": 12,
            "variants": [
                {"sku": "SRV-EXT-WAR-1Y", "title": "+12 Months Care", "price_minor": 399900}
            ],
        },
        headers=admin_headers,
    ).json()

    p_digital = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "Antivirus Pro 1-Year License",
            "category_id": c_services["id"],
            "product_type": "digital",
            "digital_delivery_meta": {"license_type": "key", "max_devices": 3},
            "variants": [{"sku": "DIG-AV-1Y", "title": "Digital Key", "price_minor": 149900}],
        },
        headers=admin_headers,
    ).json()

    # Link compatible accessory + addon + related
    phone_a = p_phone_a.json()
    phone_b = p_phone_b.json()
    assert (
        client.post(
            f"/api/v1/admin/catalog/products/{phone_a['id']}/relations",
            json={"related_product_id": p_charger["id"], "relation_type": "compatible_accessory"},
            headers=admin_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/admin/catalog/products/{phone_a['id']}/relations",
            json={"related_product_id": p_ext_warranty["id"], "relation_type": "addon"},
            headers=admin_headers,
        ).status_code
        == 201
    )
    assert (
        client.post(
            f"/api/v1/admin/catalog/products/{phone_a['id']}/relations",
            json={"related_product_id": phone_b["id"], "relation_type": "related"},
            headers=admin_headers,
        ).status_code
        == 201
    )

    return {
        "categories": {"phones": c_phones, "laptops": c_laptops, "services": c_services},
        "products": {
            "phone_a": phone_a,
            "phone_b": phone_b,
            "laptop": p_laptop.json(),
            "charger": p_charger,
            "ext_warranty": p_ext_warranty,
            "digital": p_digital,
        },
    }


def test_catalog_browse_typed_spec_filters_and_search(client: TestClient, admin_headers):
    _seed_electronics_sample(client, admin_headers)

    # Category filters endpoint returns typed filterable specs
    filters_res = client.get("/api/v1/catalog/categories/smartphones/filters")
    assert filters_res.status_code == 200
    filter_codes = [a["code"] for a in filters_res.json()]
    assert filter_codes == ["ram_gb", "storage_gb", "screen_size_in", "has_5g", "panel_type"]

    # Filter smartphones by RAM >= 12 AND 5G == true AND panel == AMOLED
    filtered = client.get(
        "/api/v1/catalog/products",
        params=[
            ("category_slug", "smartphones"),
            ("spec", "ram_gb:gte:12"),
            ("spec", "has_5g:eq:true"),
            ("spec", "panel_type:eq:AMOLED"),
        ],
    )
    assert filtered.status_code == 200
    body = filtered.json()
    assert body["total"] == 1
    assert body["items"][0]["name"] == "NovaPhone X1 Pro"

    # Decimal spec filter <= 6.5 returns Apex Lite 4G only
    small_screen = client.get(
        "/api/v1/catalog/products",
        params=[("category_slug", "smartphones"), ("spec", "screen_size_in:lte:6.5")],
    )
    assert small_screen.status_code == 200
    assert [i["name"] for i in small_screen.json()["items"]] == ["Apex Lite 4G"]

    # Search by SKU
    by_sku = client.get("/api/v1/catalog/products", params={"q": "GAN-65W"})
    assert by_sku.status_code == 200
    assert [i["name"] for i in by_sku.json()["items"]] == ["65W GaN Fast Charger"]

    # Sort ascending by price
    sorted_phones = client.get(
        "/api/v1/catalog/products",
        params={"category_slug": "smartphones", "sort": "price_asc"},
    )
    assert [i["name"] for i in sorted_phones.json()["items"]] == [
        "Apex Lite 4G",
        "NovaPhone X1 Pro",
    ]


def test_product_detail_exposes_variants_specs_accessories_and_addons(
    client: TestClient, admin_headers
):
    data = _seed_electronics_sample(client, admin_headers)
    phone_a = data["products"]["phone_a"]

    detail = client.get(f"/api/v1/catalog/products/{phone_a['slug']}")
    assert detail.status_code == 200
    d = detail.json()
    assert len(d["variants"]) == 2
    assert d["min_price_minor"] == 6999900
    assert d["max_price_minor"] == 8499900
    assert len(d["compatible_accessories"]) == 1
    assert d["compatible_accessories"][0]["name"] == "65W GaN Fast Charger"
    assert len(d["addons"]) == 1
    assert d["addons"][0]["service_kind"] == "extended_warranty"
    assert d["addons"][0]["extra_warranty_months"] == 12
    assert len(d["related_products"]) == 1
    assert d["related_products"][0]["name"] == "Apex Lite 4G"


def test_within_category_product_comparison_and_guards(client: TestClient, admin_headers):
    data = _seed_electronics_sample(client, admin_headers)
    phone_a = data["products"]["phone_a"]
    phone_b = data["products"]["phone_b"]
    laptop = data["products"]["laptop"]

    cmp_res = client.get(
        "/api/v1/catalog/compare",
        params=[("product_ids", phone_a["id"]), ("product_ids", phone_b["id"])],
    )
    assert cmp_res.status_code == 200
    c = cmp_res.json()
    assert c["category"]["slug"] == "smartphones"
    assert len(c["products"]) == 2
    specs_by_code = {s["code"]: s for s in c["specs"]}
    assert specs_by_code["ram_gb"]["values_by_product_id"][str(phone_a["id"])] == 12
    assert specs_by_code["ram_gb"]["values_by_product_id"][str(phone_b["id"])] == 8
    assert specs_by_code["ram_gb"]["differs"] is True
    assert specs_by_code["has_5g"]["values_by_product_id"][str(phone_b["id"])] is False

    # Cross-category comparison is rejected
    mismatch = client.get(
        "/api/v1/catalog/compare",
        params=[("product_ids", phone_a["id"]), ("product_ids", laptop["id"])],
    )
    assert mismatch.status_code == 400
    assert mismatch.json()["error"]["code"] == "COMPARISON_CATEGORY_MISMATCH"

    # Store toggle can disable comparison
    client.patch(
        "/api/v1/admin/settings",
        json={"feature_flags": {"comparison_enabled": False}},
        headers=admin_headers,
    )
    disabled = client.get(
        "/api/v1/catalog/compare",
        params=[("product_ids", phone_a["id"]), ("product_ids", phone_b["id"])],
    )
    assert disabled.status_code == 403
    assert disabled.json()["error"]["code"] == "FEATURE_DISABLED"


def test_catalog_validations_media_upload_and_rbac(
    client: TestClient, admin_headers, customer_headers, tmp_path: Path
):
    data = _seed_electronics_sample(client, admin_headers)
    phone_a = data["products"]["phone_a"]
    c_phones = data["categories"]["phones"]

    # Customer cannot create catalog items
    denied = client.post(
        "/api/v1/admin/catalog/brands", json={"name": "BlockedBrand"}, headers=customer_headers
    )
    assert denied.status_code == 403

    # Serial tracking on digital product is rejected
    bad_digital = client.post(
        "/api/v1/admin/catalog/products",
        json={
            "name": "Bad Digital",
            "category_id": c_phones["id"],
            "product_type": "digital",
            "requires_serial": True,
        },
        headers=admin_headers,
    )
    assert bad_digital.status_code == 400
    assert bad_digital.json()["error"]["code"] == "INVALID_SERIAL_SETTING"

    # Invalid enum attribute value is rejected
    bad_enum = client.put(
        f"/api/v1/admin/catalog/products/{phone_a['id']}/attributes",
        json=[{"attribute_code": "panel_type", "value": "CRT"}],
        headers=admin_headers,
    )
    assert bad_enum.status_code == 400
    assert bad_enum.json()["error"]["code"] == "INVALID_ATTRIBUTE_VALUE"

    # Add-on relation must point to a service product
    bad_addon = client.post(
        f"/api/v1/admin/catalog/products/{phone_a['id']}/relations",
        json={"related_product_id": data["products"]["charger"]["id"], "relation_type": "addon"},
        headers=admin_headers,
    )
    assert bad_addon.status_code == 400
    assert bad_addon.json()["error"]["code"] == "INVALID_ADDON_PRODUCT"

    # Media upload via storage adapter + delete cleanup
    storage = LocalStorageAdapter(base_dir=tmp_path, base_url="/uploads")
    set_storage_adapter(storage)
    try:
        upload = client.post(
            f"/api/v1/admin/catalog/products/{phone_a['id']}/media/upload",
            files={"file": ("front.png", b"\x89PNG\r\n\x1a\nfake", "image/png")},
            data={"alt_text": "Front view", "is_primary": "true"},
            headers=admin_headers,
        )
        assert upload.status_code == 201
        media = upload.json()
        assert media["is_primary"] is True
        assert media["url"].startswith("/uploads/")

        delete_res = client.delete(
            f"/api/v1/admin/catalog/media/{media['id']}", headers=admin_headers
        )
        assert delete_res.status_code == 204
    finally:
        set_storage_adapter(None)
