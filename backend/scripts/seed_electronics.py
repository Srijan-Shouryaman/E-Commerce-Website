"""Idempotent realistic Indian electronics store seed script (INR paise).

Run from `backend/`:
    uv run python -m scripts.seed_electronics
    uv run python -m scripts.seed_electronics --with-demo-users
"""

from __future__ import annotations

import argparse
from decimal import Decimal
import logging

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.db.seed import seed_platform_defaults, seed_rbac
from app.db.session import SessionLocal
from app.models.address import Address
from app.models.brand import Brand
from app.models.category import AttributeDefinition, Category, CategoryAttribute
from app.models.customer_profile import CustomerProfile
from app.models.inventory import InventoryAdjustment, InventoryItem, SerialNumber
from app.models.pricing import Coupon, TaxRule
from app.models.product import (
    Product,
    ProductAttributeValue,
    ProductMedia,
    ProductRelation,
    ProductVariant,
)
from app.models.role import Role
from app.models.shipping import ShippingRate, ShippingZone
from app.models.user import User
from app.services import settings_service

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
logger = logging.getLogger("seed_electronics")


def _get_or_create_brand(db: Session, name: str, slug: str) -> Brand:
    row = db.execute(select(Brand).where(Brand.slug == slug)).scalar_one_or_none()
    if row is None:
        row = Brand(name=name, slug=slug, is_active=True)
        db.add(row)
        db.flush()
    return row


def _get_or_create_category(
    db: Session, name: str, slug: str, *, description: str, sort_order: int, compare_enabled: bool = True
) -> Category:
    row = db.execute(select(Category).where(Category.slug == slug)).scalar_one_or_none()
    if row is None:
        row = Category(
            name=name,
            slug=slug,
            description=description,
            sort_order=sort_order,
            compare_enabled=compare_enabled,
            is_active=True,
        )
        db.add(row)
        db.flush()
    return row


def _get_or_create_attr(
    db: Session,
    code: str,
    name: str,
    data_type: str,
    *,
    unit: str | None = None,
    allowed_values: list[str] | None = None,
) -> AttributeDefinition:
    row = db.execute(
        select(AttributeDefinition).where(AttributeDefinition.code == code)
    ).scalar_one_or_none()
    if row is None:
        row = AttributeDefinition(
            code=code,
            name=name,
            data_type=data_type,
            unit=unit,
            allowed_values=allowed_values,
            is_filterable=True,
            is_comparable=True,
        )
        db.add(row)
        db.flush()
    return row


def _bind_category_attrs(
    db: Session, category: Category, attrs: list[AttributeDefinition]
) -> None:
    existing = set(
        db.execute(
            select(CategoryAttribute.attribute_id).where(
                CategoryAttribute.category_id == category.id
            )
        ).scalars()
    )
    for idx, attr in enumerate(attrs, start=1):
        if attr.id not in existing:
            db.add(
                CategoryAttribute(
                    category_id=category.id,
                    attribute_id=attr.id,
                    is_required=(idx <= 2),
                    sort_order=idx,
                )
            )
    db.flush()


def _upsert_product(
    db: Session,
    *,
    vendor_id: int,
    category: Category,
    brand: Brand | None,
    slug: str,
    name: str,
    product_type: str = "physical",
    short_description: str = "",
    description: str = "",
    requires_serial: bool = False,
    warranty_months: int = 0,
    return_window_days: int = 7,
    service_kind: str | None = None,
    extra_warranty_months: int = 0,
    tax_class_code: str = "electronics_18",
    digital_delivery_meta: dict | None = None,
    variants: list[dict],
    specs: dict[str, object] | None = None,
    attr_map: dict[str, AttributeDefinition] | None = None,
    image_url: str | None = None,
) -> Product:
    prod = db.execute(select(Product).where(Product.slug == slug)).scalar_one_or_none()
    if prod is not None:
        return prod

    prod = Product(
        vendor_id=vendor_id,
        category_id=category.id,
        brand_id=brand.id if brand else None,
        product_type=product_type,
        name=name,
        slug=slug,
        short_description=short_description,
        description=description,
        requires_serial=requires_serial,
        warranty_months=warranty_months,
        return_window_days=return_window_days,
        service_kind=service_kind,
        extra_warranty_months=extra_warranty_months,
        tax_class_code=tax_class_code,
        digital_delivery_meta=digital_delivery_meta,
        is_active=True,
    )
    db.add(prod)
    db.flush()

    for v in variants:
        variant = ProductVariant(
            product_id=prod.id,
            sku=v["sku"],
            title=v["title"],
            price_minor=v["price_minor"],
            compare_at_price_minor=v.get("compare_at_price_minor"),
            weight_grams=v.get("weight_grams", 0),
            option_values=v.get("option_values", {}),
            is_active=True,
        )
        db.add(variant)
        db.flush()

        # Seed inventory & serials/IMEIs for physical variants
        if product_type == "physical":
            serials = v.get("serials", [])
            serial_type = v.get("serial_type", "serial")
            qty = len(serials) if serials else v.get("stock", 15)
            db.add(
                InventoryItem(
                    variant_id=variant.id,
                    vendor_id=vendor_id,
                    on_hand=qty,
                    reserved=0,
                    low_stock_threshold=3,
                )
            )
            db.add(
                InventoryAdjustment(
                    variant_id=variant.id,
                    delta=qty,
                    reason="restock",
                    reference_type="seed",
                    reference_id=variant.sku,
                    note="Initial electronics seed stock",
                )
            )
            for s_val in serials:
                db.add(
                    SerialNumber(
                        variant_id=variant.id,
                        serial_value=s_val,
                        serial_type=serial_type,
                        status="in_stock",
                    )
                )

    if specs and attr_map:
        for code, val in specs.items():
            attr = attr_map[code]
            pav = ProductAttributeValue(product_id=prod.id, attribute_id=attr.id)
            if attr.data_type == "integer":
                pav.value_int = int(val)  # type: ignore[arg-type]
            elif attr.data_type == "decimal":
                pav.value_decimal = Decimal(str(val))
            elif attr.data_type == "boolean":
                pav.value_bool = bool(val)
            else:
                pav.value_text = str(val)
            db.add(pav)

    if image_url:
        db.add(
            ProductMedia(
                product_id=prod.id,
                url=image_url,
                media_type="image",
                alt_text=name,
                is_primary=True,
                sort_order=0,
            )
        )
    db.flush()
    return prod


def _link_relation(db: Session, src: Product, dst: Product, rel_type: str) -> None:
    exists = db.execute(
        select(ProductRelation.id).where(
            ProductRelation.product_id == src.id,
            ProductRelation.related_product_id == dst.id,
            ProductRelation.relation_type == rel_type,
        )
    ).first()
    if exists is None:
        db.add(
            ProductRelation(
                product_id=src.id,
                related_product_id=dst.id,
                relation_type=rel_type,
            )
        )


def _seed_demo_users(db: Session) -> None:
    demo_accounts = [
        ("admin@electrostore.in", "Admin1234!", "Store Admin", ["admin"], True, "+919800000001"),
        (
            "warehouse@electrostore.in",
            "Warehouse123!",
            "Warehouse Lead",
            ["warehouse"],
            False,
            "+919800000002",
        ),
        (
            "support@electrostore.in",
            "Support123!",
            "Support Specialist",
            ["support"],
            False,
            "+919800000003",
        ),
        (
            "customer@electrostore.in",
            "Customer123!",
            "Ananya Verma",
            ["customer"],
            False,
            "+919800000004",
        ),
    ]
    for email, password, full_name, role_names, is_super, phone in demo_accounts:
        user = db.execute(select(User).where(User.email == email)).scalar_one_or_none()
        if user is not None:
            continue
        roles = list(db.execute(select(Role).where(Role.name.in_(role_names))).scalars())
        user = User(
            email=email,
            full_name=full_name,
            hashed_password=hash_password(password),
            is_active=True,
            is_superuser=is_super,
            roles=roles,
        )
        db.add(user)
        db.flush()
        db.add(CustomerProfile(user_id=user.id, phone=phone))
        if "customer" in role_names:
            db.add(
                Address(
                    user_id=user.id,
                    label="Home",
                    recipient_name=full_name,
                    phone=phone,
                    line1="12 Indiranagar 100 Feet Road",
                    city="Bengaluru",
                    state="KA",
                    postal_code="560038",
                    country_code="IN",
                    is_default_shipping=True,
                    is_default_billing=True,
                )
            )


def seed_electronics(db: Session, *, with_demo_users: bool = False) -> dict[str, int]:
    """Seed a realistic Indian electronics catalog (INR paise), zones, taxes, and coupons."""
    seed_rbac(db)
    seed_platform_defaults(db)

    store = settings_service.get_store_settings(db)
    store.store_name = "ElectroStore India"
    store.currency_code = "INR"
    store.currency_minor_unit = 2
    store.tax_inclusive = True
    store.default_tax_rate_bps = 1800
    store.cod_enabled = True
    store.cod_min_order_minor = 50000  # ₹500.00
    store.cod_max_order_minor = 15000000  # ₹1,50,000.00
    store.cod_fee_minor = 4900  # ₹49.00
    store.cod_max_open_unpaid_orders = 2
    store.release_digital_before_payment = False

    vendor = settings_service.get_default_vendor(db)

    # Brands
    brands = {
        "samsung": _get_or_create_brand(db, "Samsung", "samsung"),
        "apple": _get_or_create_brand(db, "Apple", "apple"),
        "oneplus": _get_or_create_brand(db, "OnePlus", "oneplus"),
        "sony": _get_or_create_brand(db, "Sony", "sony"),
        "dell": _get_or_create_brand(db, "Dell", "dell"),
        "anker": _get_or_create_brand(db, "Anker", "anker"),
    }

    # Categories
    cats = {
        "phones": _get_or_create_category(
            db, "Smartphones", "smartphones", description="5G and flagship phones", sort_order=1
        ),
        "laptops": _get_or_create_category(
            db, "Laptops", "laptops", description="Ultrabooks and workstations", sort_order=2
        ),
        "tvs": _get_or_create_category(
            db, "Televisions", "televisions", description="4K OLED & QLED Smart TVs", sort_order=3
        ),
        "audio": _get_or_create_category(
            db, "Audio", "audio", description="Headphones, earbuds & speakers", sort_order=4
        ),
        "accessories": _get_or_create_category(
            db, "Accessories", "accessories", description="Chargers, cables & hubs", sort_order=5
        ),
        "services": _get_or_create_category(
            db,
            "Protection & Services",
            "services",
            description="Extended warranties, installation & software",
            sort_order=6,
            compare_enabled=False,
        ),
    }

    # Typed Attributes
    attrs = {
        "ram_gb": _get_or_create_attr(db, "ram_gb", "RAM", "integer", unit="GB"),
        "storage_gb": _get_or_create_attr(db, "storage_gb", "Storage", "integer", unit="GB"),
        "screen_size_in": _get_or_create_attr(
            db, "screen_size_in", "Screen Size", "decimal", unit="inch"
        ),
        "battery_mah": _get_or_create_attr(db, "battery_mah", "Battery", "integer", unit="mAh"),
        "has_5g": _get_or_create_attr(db, "has_5g", "5G Ready", "boolean"),
        "panel_type": _get_or_create_attr(
            db,
            "panel_type",
            "Display Panel",
            "enum",
            allowed_values=["IPS", "AMOLED", "OLED", "QLED", "Mini-LED"],
        ),
        "cpu": _get_or_create_attr(db, "cpu", "Processor", "string"),
        "resolution": _get_or_create_attr(
            db, "resolution", "Resolution", "enum", allowed_values=["Full HD", "4K UHD", "8K"]
        ),
        "refresh_rate_hz": _get_or_create_attr(
            db, "refresh_rate_hz", "Refresh Rate", "integer", unit="Hz"
        ),
        "anc_supported": _get_or_create_attr(
            db, "anc_supported", "Active Noise Cancellation", "boolean"
        ),
        "battery_hours": _get_or_create_attr(
            db, "battery_hours", "Battery Life", "integer", unit="hours"
        ),
    }

    _bind_category_attrs(
        db,
        cats["phones"],
        [attrs["ram_gb"], attrs["storage_gb"], attrs["screen_size_in"], attrs["battery_mah"], attrs["has_5g"], attrs["panel_type"]],
    )
    _bind_category_attrs(
        db,
        cats["laptops"],
        [attrs["cpu"], attrs["ram_gb"], attrs["storage_gb"], attrs["screen_size_in"], attrs["panel_type"]],
    )
    _bind_category_attrs(
        db,
        cats["tvs"],
        [attrs["screen_size_in"], attrs["resolution"], attrs["panel_type"], attrs["refresh_rate_hz"]],
    )
    _bind_category_attrs(
        db,
        cats["audio"],
        [attrs["anc_supported"], attrs["battery_hours"]],
    )

    # Products (all prices in INR paise)
    p_s25 = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["phones"],
        brand=brands["samsung"],
        slug="samsung-galaxy-s25-ultra",
        name="Samsung Galaxy S25 Ultra 5G",
        short_description="6.8-inch AMOLED 5G flagship with S-Pen",
        requires_serial=True,
        warranty_months=12,
        return_window_days=7,
        attr_map=attrs,
        specs={
            "ram_gb": 12,
            "storage_gb": 256,
            "screen_size_in": "6.8",
            "battery_mah": 5000,
            "has_5g": True,
            "panel_type": "AMOLED",
        },
        variants=[
            {
                "sku": "SAM-S25U-12-256",
                "title": "12GB / 256GB Titanium Gray",
                "price_minor": 12999900,
                "compare_at_price_minor": 13499900,
                "weight_grams": 232,
                "option_values": {"ram": "12GB", "storage": "256GB", "color": "Titanium Gray"},
                "serial_type": "imei",
                "serials": [
                    "IMEI358901234560001",
                    "IMEI358901234560002",
                    "IMEI358901234560003",
                    "IMEI358901234560004",
                    "IMEI358901234560005",
                ],
            },
            {
                "sku": "SAM-S25U-12-512",
                "title": "12GB / 512GB Titanium Black",
                "price_minor": 14199900,
                "weight_grams": 232,
                "option_values": {"ram": "12GB", "storage": "512GB", "color": "Titanium Black"},
                "serial_type": "imei",
                "serials": ["IMEI358901234560101", "IMEI358901234560102", "IMEI358901234560103"],
            },
        ],
        image_url="https://cdn.electrostore.in/products/galaxy-s25-ultra.webp",
    )

    p_op13 = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["phones"],
        brand=brands["oneplus"],
        slug="oneplus-13-5g",
        name="OnePlus 13 5G",
        short_description="16GB RAM, 6000mAh battery, 100W fast charging",
        requires_serial=True,
        warranty_months=12,
        return_window_days=7,
        attr_map=attrs,
        specs={
            "ram_gb": 16,
            "storage_gb": 512,
            "screen_size_in": "6.82",
            "battery_mah": 6000,
            "has_5g": True,
            "panel_type": "AMOLED",
        },
        variants=[
            {
                "sku": "OP13-16-512",
                "title": "16GB / 512GB Midnight Ocean",
                "price_minor": 7699900,
                "weight_grams": 210,
                "option_values": {"ram": "16GB", "storage": "512GB"},
                "serial_type": "imei",
                "serials": [
                    "IMEI864201234560001",
                    "IMEI864201234560002",
                    "IMEI864201234560003",
                    "IMEI864201234560004",
                ],
            }
        ],
        image_url="https://cdn.electrostore.in/products/oneplus-13.webp",
    )

    p_iphone = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["phones"],
        brand=brands["apple"],
        slug="apple-iphone-16-pro",
        name="Apple iPhone 16 Pro",
        short_description="A18 Pro chip, 6.3-inch OLED ProMotion display",
        requires_serial=True,
        warranty_months=12,
        return_window_days=7,
        attr_map=attrs,
        specs={
            "ram_gb": 8,
            "storage_gb": 256,
            "screen_size_in": "6.3",
            "battery_mah": 3582,
            "has_5g": True,
            "panel_type": "OLED",
        },
        variants=[
            {
                "sku": "APL-IP16P-256",
                "title": "256GB Desert Titanium",
                "price_minor": 12990000,
                "weight_grams": 199,
                "option_values": {"storage": "256GB", "color": "Desert Titanium"},
                "serial_type": "imei",
                "serials": ["IMEI359901234560001", "IMEI359901234560002", "IMEI359901234560003"],
            }
        ],
    )

    p_xps = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["laptops"],
        brand=brands["dell"],
        slug="dell-xps-14-oled",
        name="Dell XPS 14 OLED",
        short_description="Intel Core Ultra 7, 16GB RAM, 1TB SSD",
        requires_serial=True,
        warranty_months=24,
        return_window_days=7,
        attr_map=attrs,
        specs={
            "cpu": "Intel Core Ultra 7 155H",
            "ram_gb": 16,
            "storage_gb": 1024,
            "screen_size_in": "14.5",
            "panel_type": "OLED",
        },
        variants=[
            {
                "sku": "DELL-XPS14-16-1T",
                "title": "16GB / 1TB Platinum",
                "price_minor": 14499000,
                "weight_grams": 1680,
                "serial_type": "serial",
                "serials": ["SN-XPS14-IN-0001", "SN-XPS14-IN-0002", "SN-XPS14-IN-0003"],
            }
        ],
    )

    p_tv = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["tvs"],
        brand=brands["sony"],
        slug="sony-bravia-55-4k-oled",
        name='Sony Bravia 55" 4K OLED Smart TV',
        short_description="55-inch 4K UHD 120Hz OLED Google TV",
        requires_serial=True,
        warranty_months=24,
        return_window_days=10,
        attr_map=attrs,
        specs={
            "screen_size_in": "55.0",
            "resolution": "4K UHD",
            "panel_type": "OLED",
            "refresh_rate_hz": 120,
        },
        variants=[
            {
                "sku": "SONY-BR55-OLED",
                "title": "55-inch 4K OLED",
                "price_minor": 13999000,
                "weight_grams": 18500,
                "serial_type": "serial",
                "serials": ["SN-BRAVIA55-0001", "SN-BRAVIA55-0002"],
            }
        ],
    )

    p_xm5 = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["audio"],
        brand=brands["sony"],
        slug="sony-wh-1000xm5",
        name="Sony WH-1000XM5 Wireless ANC Headphones",
        short_description="Industry-leading ANC with 30-hour battery life",
        requires_serial=True,
        warranty_months=12,
        return_window_days=7,
        attr_map=attrs,
        specs={"anc_supported": True, "battery_hours": 30},
        variants=[
            {
                "sku": "SONY-XM5-BLK",
                "title": "Midnight Black",
                "price_minor": 2999000,
                "weight_grams": 250,
                "serial_type": "serial",
                "serials": ["SN-XM5-IN-0001", "SN-XM5-IN-0002", "SN-XM5-IN-0003", "SN-XM5-IN-0004"],
            }
        ],
    )

    p_charger = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["accessories"],
        brand=brands["anker"],
        slug="anker-65w-gan-charger",
        name="Anker 65W GaN Prime 3-Port Charger",
        short_description="Compact USB-C PD fast charger for phones and laptops",
        requires_serial=False,
        warranty_months=18,
        return_window_days=10,
        tax_class_code="accessories_12",
        variants=[
            {
                "sku": "ANK-GAN-65W",
                "title": "Black (3-Port USB-C/A)",
                "price_minor": 349900,
                "weight_grams": 130,
                "stock": 50,
            }
        ],
    )

    # Service Add-ons & Digital product
    p_ext_warranty = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["services"],
        brand=None,
        slug="extended-warranty-1-year",
        name="ElectroCare 1-Year Extended Warranty",
        product_type="service",
        service_kind="extended_warranty",
        extra_warranty_months=12,
        return_window_days=0,
        tax_class_code="services_18",
        variants=[
            {"sku": "CARE-EXT-12M", "title": "+12 Months Protection", "price_minor": 399900}
        ],
    )

    p_tv_install = _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["services"],
        brand=None,
        slug="tv-wall-mount-installation",
        name="Professional TV Wall-Mount Installation",
        product_type="service",
        service_kind="installation",
        return_window_days=0,
        tax_class_code="services_18",
        variants=[
            {"sku": "SRV-TV-INSTALL", "title": "On-site Technician Visit", "price_minor": 149900}
        ],
    )

    _upsert_product(
        db,
        vendor_id=vendor.id,
        category=cats["services"],
        brand=None,
        slug="device-security-suite-1y",
        name="Device Security Suite (1-Year Digital License)",
        product_type="digital",
        return_window_days=0,
        tax_class_code="services_18",
        digital_delivery_meta={
            "license_portal": "https://licenses.electrostore.in/redeem",
            "max_devices": 3,
        },
        variants=[
            {"sku": "DIG-SEC-1Y", "title": "3 Devices / 1 Year", "price_minor": 129900}
        ],
    )

    # Product Relations (compatible accessories, related, add-ons)
    for phone in (p_s25, p_op13, p_iphone):
        _link_relation(db, phone, p_charger, "compatible_accessory")
        _link_relation(db, phone, p_xm5, "compatible_accessory")
        _link_relation(db, phone, p_ext_warranty, "addon")
    _link_relation(db, p_s25, p_op13, "related")
    _link_relation(db, p_s25, p_iphone, "related")
    _link_relation(db, p_xps, p_charger, "compatible_accessory")
    _link_relation(db, p_xps, p_ext_warranty, "addon")
    _link_relation(db, p_tv, p_ext_warranty, "addon")
    _link_relation(db, p_tv, p_tv_install, "addon")

    # Tax Rules (India GST)
    tax_rules = [
        ("India GST 18% Electronics", "electronics_18", "IN", 1800, 10),
        ("India GST 12% Accessories", "accessories_12", "IN", 1200, 10),
        ("India GST 18% Services", "services_18", "IN", 1800, 10),
        ("India GST 18% Standard", "standard", "IN", 1800, 5),
    ]
    for name, tclass, cc, rate_bps, prio in tax_rules:
        exists = db.execute(select(TaxRule.id).where(TaxRule.name == name)).first()
        if exists is None:
            db.add(
                TaxRule(
                    name=name,
                    tax_class_code=tclass,
                    country_code=cc,
                    rate_bps=rate_bps,
                    priority=prio,
                    is_active=True,
                )
            )

    # Coupons
    coupons = [
        {
            "code": "WELCOME10",
            "description": "10% off up to ₹2,500 on orders above ₹5,000",
            "discount_type": "percent_bps",
            "value": 1000,
            "min_order_minor": 500000,
            "max_discount_minor": 250000,
            "per_user_limit": 1,
        },
        {
            "code": "FESTIVE2000",
            "description": "Flat ₹2,000 off orders above ₹25,000",
            "discount_type": "fixed_minor",
            "value": 200000,
            "min_order_minor": 2500000,
        },
        {
            "code": "FREESHIP",
            "description": "Free shipping on orders above ₹1,000",
            "discount_type": "free_shipping",
            "value": 0,
            "min_order_minor": 100000,
        },
    ]
    for c in coupons:
        if db.execute(select(Coupon.id).where(Coupon.code == c["code"])).first() is None:
            db.add(Coupon(**c, is_active=True))

    # Shipping Zones & Rates
    zones = [
        (
            "India Metro Cities",
            ["IN"],
            None,
            ["560*", "400*", "110*", "600*", "500*", "700*", "411*"],
            True,
            20,
            [
                ("Standard Courier", "standard", "flat", 9900, 0, 500000, 2, 4),
                ("Express Air", "express", "flat", 24900, 0, None, 1, 2),
            ],
        ),
        (
            "Rest of India",
            ["IN"],
            None,
            None,
            True,
            10,
            [("National Standard", "standard", "flat", 14900, 0, 1000000, 4, 7)],
        ),
        (
            "Remote Islands (Prepay Only)",
            ["IN"],
            None,
            ["744*", "682*"],
            False,
            30,
            [("Island Air Parcel", "express", "flat", 39900, 0, None, 6, 10)],
        ),
    ]
    for z_name, countries, regions, postals, cod_ok, prio, rates in zones:
        zone = db.execute(select(ShippingZone).where(ShippingZone.name == z_name)).scalar_one_or_none()
        if zone is None:
            zone = ShippingZone(
                name=z_name,
                country_codes=countries,
                region_codes=regions,
                postal_patterns=postals,
                cod_supported=cod_ok,
                priority=prio,
                is_active=True,
            )
            db.add(zone)
            db.flush()
            for r_name, carrier, r_type, base_p, per_kg, free_above, d_min, d_max in rates:
                db.add(
                    ShippingRate(
                        zone_id=zone.id,
                        name=r_name,
                        carrier_code=carrier,
                        rate_type=r_type,
                        base_price_minor=base_p,
                        per_kg_minor=per_kg,
                        free_above_minor=free_above,
                        min_days=d_min,
                        max_days=d_max,
                        is_active=True,
                    )
                )

    if with_demo_users:
        _seed_demo_users(db)

    db.commit()
    return {
        "categories": len(cats),
        "brands": len(brands),
        "attributes": len(attrs),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Seed realistic Indian electronics catalog (INR)")
    parser.add_argument(
        "--with-demo-users",
        action="store_true",
        help="Also create demo admin/warehouse/support/customer accounts for local dev",
    )
    args = parser.parse_args()
    with SessionLocal() as db:
        summary = seed_electronics(db, with_demo_users=args.with_demo_users)
    logger.info("Seed complete: %s", summary)


if __name__ == "__main__":
    main()
