from __future__ import annotations

from decimal import Decimal, InvalidOperation
import re
from typing import Any

from fastapi import status
from sqlalchemy import asc, desc, exists, func, or_, select
from sqlalchemy.orm import Session, selectinload

from app.adapters.storage import get_storage_adapter
from app.core.errors import AppError
from app.models.brand import Brand
from app.models.category import AttributeDefinition, Category, CategoryAttribute
from app.models.product import (
    Product,
    ProductAttributeValue,
    ProductMedia,
    ProductRelation,
    ProductVariant,
)
from app.schemas.catalog import (
    AttributeDefinitionCreate,
    AttributeDefinitionRead,
    AttributeDefinitionUpdate,
    BrandCreate,
    BrandRead,
    BrandUpdate,
    CategoryAttributeBind,
    CategoryAttributeRead,
    CategoryBrief,
    CategoryCreate,
    CategoryRead,
    CategoryUpdate,
    ComparisonSpecRow,
    MediaCreate,
    MediaRead,
    ProductAttributeInput,
    ProductAttributeRead,
    ProductComparisonResponse,
    ProductCreate,
    ProductDetail,
    ProductRelationCreate,
    ProductSummary,
    ProductUpdate,
    RelatedProductBrief,
    VariantCreate,
    VariantRead,
    VariantUpdate,
)
from app.services import audit_service, settings_service

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_ALLOWED_UPLOAD_PREFIXES = ("image/", "video/", "application/pdf")
_MAX_UPLOAD_BYTES = 10 * 1024 * 1024


def _slugify(value: str) -> str:
    slug = _SLUG_RE.sub("-", value.strip().lower()).strip("-")
    if not slug:
        raise AppError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code="INVALID_SLUG",
            message="Slug must contain alphanumeric characters",
        )
    return slug


# ---------------------------------------------------------------------------
# Brands
# ---------------------------------------------------------------------------


def list_brands(db: Session, *, active_only: bool = True) -> list[Brand]:
    stmt = select(Brand).order_by(Brand.name)
    if active_only:
        stmt = stmt.where(Brand.is_active.is_(True))
    return list(db.execute(stmt).scalars())


def create_brand(
    db: Session,
    data: BrandCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Brand:
    slug = _slugify(data.slug or data.name)
    if db.execute(select(Brand.id).where(Brand.slug == slug)).first() is not None:
        raise AppError(
            status_code=status.HTTP_409_CONFLICT,
            code="BRAND_SLUG_EXISTS",
            message=f"Brand with slug '{slug}' already exists",
        )
    brand = Brand(
        name=data.name.strip(),
        slug=slug,
        logo_url=data.logo_url,
        is_active=data.is_active,
    )
    db.add(brand)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.brand.create",
        resource_type="brand",
        resource_id=brand.id,
        after={"name": brand.name, "slug": brand.slug},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(brand)
    return brand


def update_brand(
    db: Session,
    brand_id: int,
    data: BrandUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> Brand:
    brand = db.get(Brand, brand_id)
    if brand is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "BRAND_NOT_FOUND", "Brand not found")
    fields = data.model_dump(exclude_unset=True)
    if "slug" in fields and fields["slug"] is not None:
        slug = _slugify(fields["slug"])
        exists_other = db.execute(
            select(Brand.id).where(Brand.slug == slug, Brand.id != brand_id)
        ).first()
        if exists_other:
            raise AppError(
                status.HTTP_409_CONFLICT, "BRAND_SLUG_EXISTS", "Brand slug already exists"
            )
        brand.slug = slug
    for field in ("name", "logo_url", "is_active"):
        if field in fields:
            setattr(brand, field, fields[field])
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.brand.update",
        resource_type="brand",
        resource_id=brand.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(brand)
    return brand


# ---------------------------------------------------------------------------
# Attribute Definitions
# ---------------------------------------------------------------------------


def list_attribute_definitions(db: Session) -> list[AttributeDefinition]:
    return list(db.execute(select(AttributeDefinition).order_by(AttributeDefinition.code)).scalars())


def create_attribute_definition(
    db: Session,
    data: AttributeDefinitionCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> AttributeDefinition:
    if data.data_type == "enum" and not data.allowed_values:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ATTRIBUTE_DEFINITION",
            "Enum attributes require non-empty allowed_values",
        )
    if (
        db.execute(select(AttributeDefinition.id).where(AttributeDefinition.code == data.code)).first()
        is not None
    ):
        raise AppError(
            status.HTTP_409_CONFLICT,
            "ATTRIBUTE_CODE_EXISTS",
            f"Attribute '{data.code}' already exists",
        )
    attr = AttributeDefinition(**data.model_dump())
    db.add(attr)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.attribute.create",
        resource_type="attribute_definition",
        resource_id=attr.id,
        after={"code": attr.code, "data_type": attr.data_type},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(attr)
    return attr


def update_attribute_definition(
    db: Session,
    attribute_id: int,
    data: AttributeDefinitionUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> AttributeDefinition:
    attr = db.get(AttributeDefinition, attribute_id)
    if attr is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "ATTRIBUTE_NOT_FOUND", "Attribute not found")
    fields = data.model_dump(exclude_unset=True)
    if attr.data_type == "enum" and "allowed_values" in fields and not fields["allowed_values"]:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ATTRIBUTE_DEFINITION",
            "Enum attributes require non-empty allowed_values",
        )
    for k, v in fields.items():
        setattr(attr, k, v)
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.attribute.update",
        resource_type="attribute_definition",
        resource_id=attr.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(attr)
    return attr


# ---------------------------------------------------------------------------
# Categories
# ---------------------------------------------------------------------------


def _serialize_category(category: Category) -> CategoryRead:
    attrs = [
        CategoryAttributeRead(
            attribute=AttributeDefinitionRead.model_validate(ca.attribute),
            is_required=ca.is_required,
            sort_order=ca.sort_order,
        )
        for ca in sorted(category.category_attributes, key=lambda x: x.sort_order)
    ]
    return CategoryRead(
        id=category.id,
        parent_id=category.parent_id,
        name=category.name,
        slug=category.slug,
        description=category.description,
        is_active=category.is_active,
        sort_order=category.sort_order,
        compare_enabled=category.compare_enabled,
        attributes=attrs,
    )


def list_categories(db: Session, *, active_only: bool = True) -> list[CategoryRead]:
    stmt = (
        select(Category)
        .options(selectinload(Category.category_attributes).selectinload(CategoryAttribute.attribute))
        .order_by(Category.sort_order, Category.name)
    )
    if active_only:
        stmt = stmt.where(Category.is_active.is_(True))
    return [_serialize_category(c) for c in db.execute(stmt).scalars()]


def get_category_by_slug(db: Session, slug: str, *, active_only: bool = True) -> CategoryRead:
    stmt = (
        select(Category)
        .where(Category.slug == slug)
        .options(selectinload(Category.category_attributes).selectinload(CategoryAttribute.attribute))
    )
    if active_only:
        stmt = stmt.where(Category.is_active.is_(True))
    category = db.execute(stmt).scalar_one_or_none()
    if category is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Category not found")
    return _serialize_category(category)


def get_category_filters(db: Session, slug: str) -> list[AttributeDefinitionRead]:
    cat = get_category_by_slug(db, slug, active_only=True)
    return [ca.attribute for ca in cat.attributes if ca.attribute.is_filterable]


def create_category(
    db: Session,
    data: CategoryCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> CategoryRead:
    slug = _slugify(data.slug or data.name)
    if db.execute(select(Category.id).where(Category.slug == slug)).first() is not None:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "CATEGORY_SLUG_EXISTS",
            f"Category with slug '{slug}' already exists",
        )
    if data.parent_id is not None and db.get(Category, data.parent_id) is None:
        raise AppError(
            status.HTTP_404_NOT_FOUND, "PARENT_CATEGORY_NOT_FOUND", "Parent category not found"
        )

    cat = Category(
        name=data.name.strip(),
        slug=slug,
        parent_id=data.parent_id,
        description=data.description,
        is_active=data.is_active,
        sort_order=data.sort_order,
        compare_enabled=data.compare_enabled,
    )
    db.add(cat)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.category.create",
        resource_type="category",
        resource_id=cat.id,
        after={"name": cat.name, "slug": cat.slug},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_category_by_slug(db, cat.slug, active_only=False)


def update_category(
    db: Session,
    category_id: int,
    data: CategoryUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> CategoryRead:
    cat = db.get(Category, category_id)
    if cat is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Category not found")
    fields = data.model_dump(exclude_unset=True)
    if "parent_id" in fields and fields["parent_id"] == category_id:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PARENT_CATEGORY",
            "Category cannot be its own parent",
        )
    if "slug" in fields and fields["slug"] is not None:
        slug = _slugify(fields["slug"])
        if (
            db.execute(select(Category.id).where(Category.slug == slug, Category.id != category_id)).first()
            is not None
        ):
            raise AppError(
                status.HTTP_409_CONFLICT, "CATEGORY_SLUG_EXISTS", "Category slug already exists"
            )
        cat.slug = slug
    for k in ("name", "parent_id", "description", "is_active", "sort_order", "compare_enabled"):
        if k in fields:
            setattr(cat, k, fields[k])
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.category.update",
        resource_type="category",
        resource_id=cat.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_category_by_slug(db, cat.slug, active_only=False)


def set_category_attributes(
    db: Session,
    category_id: int,
    bindings: list[CategoryAttributeBind],
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> CategoryRead:
    cat = db.execute(
        select(Category)
        .where(Category.id == category_id)
        .options(selectinload(Category.category_attributes))
    ).scalar_one_or_none()
    if cat is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Category not found")

    attr_ids = {b.attribute_id for b in bindings}
    if attr_ids:
        found = set(
            db.execute(
                select(AttributeDefinition.id).where(AttributeDefinition.id.in_(attr_ids))
            ).scalars()
        )
        missing = attr_ids - found
        if missing:
            raise AppError(
                status.HTTP_404_NOT_FOUND,
                "ATTRIBUTE_NOT_FOUND",
                f"Unknown attribute IDs: {sorted(missing)}",
            )

    cat.category_attributes.clear()
    db.flush()
    for b in bindings:
        cat.category_attributes.append(
            CategoryAttribute(
                category_id=cat.id,
                attribute_id=b.attribute_id,
                is_required=b.is_required,
                sort_order=b.sort_order,
            )
        )
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.category.set_attributes",
        resource_type="category",
        resource_id=cat.id,
        after={"attribute_ids": [b.attribute_id for b in bindings]},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_category_by_slug(db, cat.slug, active_only=False)


def _get_category_and_descendant_ids(db: Session, root_id: int) -> list[int]:
    rows = db.execute(select(Category.id, Category.parent_id)).all()
    children_map: dict[int | None, list[int]] = {}
    for cid, pid in rows:
        children_map.setdefault(pid, []).append(cid)
    result = []
    stack = [root_id]
    while stack:
        current = stack.pop()
        if current not in result:
            result.append(current)
            stack.extend(children_map.get(current, []))
    return result


# ---------------------------------------------------------------------------
# Typed Attribute Coercion & Serialization Helpers
# ---------------------------------------------------------------------------


def _coerce_attribute_value(
    attr: AttributeDefinition, raw: Any
) -> tuple[str | None, int | None, Decimal | None, bool | None]:
    if raw is None:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ATTRIBUTE_VALUE",
            f"Attribute '{attr.code}' value cannot be null",
        )
    dtype = attr.data_type
    if dtype == "integer":
        if isinstance(raw, bool):
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ATTRIBUTE_VALUE",
                f"Attribute '{attr.code}' must be an integer",
            )
        try:
            return None, int(raw), None, None
        except (TypeError, ValueError):
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ATTRIBUTE_VALUE",
                f"Attribute '{attr.code}' must be an integer",
            )
    if dtype == "decimal":
        if isinstance(raw, bool):
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ATTRIBUTE_VALUE",
                f"Attribute '{attr.code}' must be a decimal number",
            )
        try:
            return None, None, Decimal(str(raw)), None
        except (InvalidOperation, ValueError):
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ATTRIBUTE_VALUE",
                f"Attribute '{attr.code}' must be a decimal number",
            )
    if dtype == "boolean":
        if isinstance(raw, bool):
            return None, None, None, raw
        if isinstance(raw, str) and raw.lower() in {"true", "false", "1", "0"}:
            return None, None, None, raw.lower() in {"true", "1"}
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ATTRIBUTE_VALUE",
            f"Attribute '{attr.code}' must be a boolean",
        )
    if dtype == "enum":
        val = str(raw)
        allowed = attr.allowed_values or []
        if val not in allowed:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_ATTRIBUTE_VALUE",
                f"Attribute '{attr.code}' must be one of {allowed}",
            )
        return val, None, None, None
    # string
    return str(raw), None, None, None


def _apply_product_attributes(
    db: Session, product: Product, items: list[ProductAttributeInput]
) -> None:
    if not items:
        return
    codes = {i.attribute_code for i in items}
    attrs = {
        a.code: a
        for a in db.execute(
            select(AttributeDefinition).where(AttributeDefinition.code.in_(codes))
        ).scalars()
    }
    missing = codes - set(attrs)
    if missing:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "UNKNOWN_ATTRIBUTE_CODE",
            f"Unknown attribute codes: {sorted(missing)}",
        )

    valid_variant_ids = {v.id for v in product.variants}
    for item in items:
        if item.variant_id is not None and item.variant_id not in valid_variant_ids:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_VARIANT_ID",
                f"Variant {item.variant_id} does not belong to product {product.id}",
            )
        attr = attrs[item.attribute_code]
        v_text, v_int, v_dec, v_bool = _coerce_attribute_value(attr, item.value)
        product.attribute_values.append(
            ProductAttributeValue(
                product_id=product.id,
                variant_id=item.variant_id,
                attribute_id=attr.id,
                value_text=v_text,
                value_int=v_int,
                value_decimal=v_dec,
                value_bool=v_bool,
            )
        )


def _product_price_range(product: Product) -> tuple[int | None, int | None]:
    prices = [v.price_minor for v in product.variants if v.is_active]
    if not prices:
        prices = [v.price_minor for v in product.variants]
    if not prices:
        return None, None
    return min(prices), max(prices)


def _primary_image_url(product: Product) -> str | None:
    for m in product.media:
        if m.is_primary:
            return m.url
    return product.media[0].url if product.media else None


def _serialize_summary(product: Product) -> ProductSummary:
    min_p, max_p = _product_price_range(product)
    return ProductSummary(
        id=product.id,
        name=product.name,
        slug=product.slug,
        product_type=product.product_type,
        short_description=product.short_description,
        is_active=product.is_active,
        requires_serial=product.requires_serial,
        warranty_months=product.warranty_months,
        return_window_days=product.return_window_days,
        category=CategoryBrief.model_validate(product.category),
        brand=BrandRead.model_validate(product.brand) if product.brand else None,
        min_price_minor=min_p,
        max_price_minor=max_p,
        primary_image_url=_primary_image_url(product),
        variant_count=len(product.variants),
    )


def _serialize_related(rel: ProductRelation) -> RelatedProductBrief:
    target = rel.related_product
    min_p, _ = _product_price_range(target)
    active_variants = [v for v in target.variants if v.is_active] or target.variants
    return RelatedProductBrief(
        relation_id=rel.id,
        relation_type=rel.relation_type,
        product_id=target.id,
        name=target.name,
        slug=target.slug,
        product_type=target.product_type,
        service_kind=target.service_kind,
        extra_warranty_months=target.extra_warranty_months,
        min_price_minor=min_p,
        primary_image_url=_primary_image_url(target),
        default_variant_id=active_variants[0].id if active_variants else None,
    )


def _serialize_detail(product: Product) -> ProductDetail:
    summary = _serialize_summary(product)
    attributes = [
        ProductAttributeRead(
            attribute_id=av.attribute_id,
            code=av.attribute.code,
            name=av.attribute.name,
            data_type=av.attribute.data_type,
            unit=av.attribute.unit,
            value=av.typed_value,
            variant_id=av.variant_id,
        )
        for av in product.attribute_values
    ]
    compat = []
    related = []
    addons = []
    for rel in product.relations:
        if not rel.related_product.is_active:
            continue
        brief = _serialize_related(rel)
        if rel.relation_type == "compatible_accessory":
            compat.append(brief)
        elif rel.relation_type == "related":
            related.append(brief)
        elif rel.relation_type == "addon":
            addons.append(brief)

    return ProductDetail(
        **summary.model_dump(),
        vendor_id=product.vendor_id,
        description=product.description,
        service_kind=product.service_kind,
        extra_warranty_months=product.extra_warranty_months,
        tax_class_code=product.tax_class_code,
        created_at=product.created_at,
        updated_at=product.updated_at,
        variants=[VariantRead.model_validate(v) for v in product.variants],
        attributes=attributes,
        media=[MediaRead.model_validate(m) for m in product.media],
        compatible_accessories=compat,
        related_products=related,
        addons=addons,
    )


def _product_detail_options():
    return [
        selectinload(Product.category),
        selectinload(Product.brand),
        selectinload(Product.variants),
        selectinload(Product.media),
        selectinload(Product.attribute_values).selectinload(ProductAttributeValue.attribute),
        selectinload(Product.relations)
        .selectinload(ProductRelation.related_product)
        .selectinload(Product.variants),
        selectinload(Product.relations)
        .selectinload(ProductRelation.related_product)
        .selectinload(Product.media),
    ]


# ---------------------------------------------------------------------------
# Products, Variants, Media, Relations CRUD
# ---------------------------------------------------------------------------


def get_product_detail(
    db: Session, *, product_id: int | None = None, slug: str | None = None, active_only: bool = True
) -> ProductDetail:
    stmt = select(Product).options(*_product_detail_options())
    if product_id is not None:
        stmt = stmt.where(Product.id == product_id)
    elif slug is not None:
        stmt = stmt.where(Product.slug == slug)
    else:
        raise AppError(status.HTTP_400_BAD_REQUEST, "BAD_REQUEST", "Provide product_id or slug")
    if active_only:
        stmt = stmt.where(Product.is_active.is_(True))
    product = db.execute(stmt).scalar_one_or_none()
    if product is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    return _serialize_detail(product)


def create_product(
    db: Session,
    data: ProductCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ProductDetail:
    slug = _slugify(data.slug or data.name)
    if db.execute(select(Product.id).where(Product.slug == slug)).first() is not None:
        raise AppError(
            status.HTTP_409_CONFLICT,
            "PRODUCT_SLUG_EXISTS",
            f"Product with slug '{slug}' already exists",
        )
    if db.get(Category, data.category_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Category not found")
    if data.brand_id is not None and db.get(Brand, data.brand_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "BRAND_NOT_FOUND", "Brand not found")

    vendor_id = data.vendor_id or settings_service.get_default_vendor(db).id

    if data.product_type != "physical" and data.requires_serial:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SERIAL_SETTING",
            "Only physical products can require serial/IMEI tracking",
        )

    skus = [v.sku.strip() for v in data.variants]
    if len(skus) != len(set(skus)):
        raise AppError(status.HTTP_409_CONFLICT, "DUPLICATE_SKU", "Duplicate SKU in request")
    if skus:
        existing_skus = list(
            db.execute(select(ProductVariant.sku).where(ProductVariant.sku.in_(skus))).scalars()
        )
        if existing_skus:
            raise AppError(
                status.HTTP_409_CONFLICT,
                "SKU_EXISTS",
                f"SKUs already exist: {', '.join(existing_skus)}",
            )

    product = Product(
        vendor_id=vendor_id,
        category_id=data.category_id,
        brand_id=data.brand_id,
        product_type=data.product_type,
        name=data.name.strip(),
        slug=slug,
        short_description=data.short_description,
        description=data.description,
        is_active=data.is_active,
        requires_serial=data.requires_serial,
        warranty_months=data.warranty_months,
        return_window_days=data.return_window_days,
        service_kind=data.service_kind,
        extra_warranty_months=data.extra_warranty_months,
        tax_class_code=data.tax_class_code,
        digital_delivery_meta=data.digital_delivery_meta,
    )
    db.add(product)
    db.flush()

    for v in data.variants:
        product.variants.append(
            ProductVariant(
                product_id=product.id,
                sku=v.sku.strip(),
                barcode=v.barcode,
                title=v.title.strip(),
                price_minor=v.price_minor,
                compare_at_price_minor=v.compare_at_price_minor,
                cost_minor=v.cost_minor,
                weight_grams=v.weight_grams,
                is_active=v.is_active,
                option_values=v.option_values,
            )
        )
    db.flush()

    _apply_product_attributes(db, product, data.attributes)

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.product.create",
        resource_type="product",
        resource_id=product.id,
        after={"name": product.name, "slug": product.slug, "product_type": product.product_type},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_product_detail(db, product_id=product.id, active_only=False)


def update_product(
    db: Session,
    product_id: int,
    data: ProductUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ProductDetail:
    product = db.get(Product, product_id)
    if product is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    fields = data.model_dump(exclude_unset=True)
    if "slug" in fields and fields["slug"] is not None:
        slug = _slugify(fields["slug"])
        if (
            db.execute(select(Product.id).where(Product.slug == slug, Product.id != product_id)).first()
            is not None
        ):
            raise AppError(
                status.HTTP_409_CONFLICT, "PRODUCT_SLUG_EXISTS", "Product slug already exists"
            )
        product.slug = slug
    if "category_id" in fields and fields["category_id"] is not None:
        if db.get(Category, fields["category_id"]) is None:
            raise AppError(status.HTTP_404_NOT_FOUND, "CATEGORY_NOT_FOUND", "Category not found")
    if "brand_id" in fields and fields["brand_id"] is not None:
        if db.get(Brand, fields["brand_id"]) is None:
            raise AppError(status.HTTP_404_NOT_FOUND, "BRAND_NOT_FOUND", "Brand not found")

    next_type = fields.get("product_type", product.product_type)
    next_serial = fields.get("requires_serial", product.requires_serial)
    if next_type != "physical" and next_serial:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SERIAL_SETTING",
            "Only physical products can require serial/IMEI tracking",
        )

    for k, v in fields.items():
        if k != "slug":
            setattr(product, k, v)

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.product.update",
        resource_type="product",
        resource_id=product.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_product_detail(db, product_id=product.id, active_only=False)


def replace_product_attributes(
    db: Session,
    product_id: int,
    items: list[ProductAttributeInput],
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ProductDetail:
    product = db.execute(
        select(Product)
        .where(Product.id == product_id)
        .options(selectinload(Product.variants), selectinload(Product.attribute_values))
    ).scalar_one_or_none()
    if product is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")

    product.attribute_values.clear()
    db.flush()
    _apply_product_attributes(db, product, items)

    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.product.set_attributes",
        resource_type="product",
        resource_id=product.id,
        after={"count": len(items)},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    return get_product_detail(db, product_id=product.id, active_only=False)


def add_variant(
    db: Session,
    product_id: int,
    data: VariantCreate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ProductVariant:
    if db.get(Product, product_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    sku = data.sku.strip()
    if db.execute(select(ProductVariant.id).where(ProductVariant.sku == sku)).first() is not None:
        raise AppError(status.HTTP_409_CONFLICT, "SKU_EXISTS", f"SKU '{sku}' already exists")
    variant = ProductVariant(
        product_id=product_id,
        sku=sku,
        barcode=data.barcode,
        title=data.title.strip(),
        price_minor=data.price_minor,
        compare_at_price_minor=data.compare_at_price_minor,
        cost_minor=data.cost_minor,
        weight_grams=data.weight_grams,
        is_active=data.is_active,
        option_values=data.option_values,
    )
    db.add(variant)
    db.flush()
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.variant.create",
        resource_type="product_variant",
        resource_id=variant.id,
        after={"sku": variant.sku, "price_minor": variant.price_minor},
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(variant)
    return variant


def update_variant(
    db: Session,
    variant_id: int,
    data: VariantUpdate,
    *,
    actor_user_id: int | None = None,
    ip_address: str | None = None,
    request_id: str | None = None,
) -> ProductVariant:
    variant = db.get(ProductVariant, variant_id)
    if variant is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "VARIANT_NOT_FOUND", "Variant not found")
    fields = data.model_dump(exclude_unset=True)
    if "sku" in fields and fields["sku"] is not None:
        sku = fields["sku"].strip()
        if (
            db.execute(
                select(ProductVariant.id).where(
                    ProductVariant.sku == sku, ProductVariant.id != variant_id
                )
            ).first()
            is not None
        ):
            raise AppError(status.HTTP_409_CONFLICT, "SKU_EXISTS", f"SKU '{sku}' already exists")
        variant.sku = sku
    for k, v in fields.items():
        if k != "sku":
            setattr(variant, k, v)
    audit_service.record_audit(
        db,
        actor_user_id=actor_user_id,
        action="catalog.variant.update",
        resource_type="product_variant",
        resource_id=variant.id,
        after=fields,
        ip_address=ip_address,
        request_id=request_id,
    )
    db.commit()
    db.refresh(variant)
    return variant


def add_media_url(
    db: Session,
    product_id: int,
    data: MediaCreate,
) -> ProductMedia:
    if db.get(Product, product_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    if data.is_primary:
        existing = db.execute(
            select(ProductMedia).where(
                ProductMedia.product_id == product_id, ProductMedia.is_primary.is_(True)
            )
        ).scalars()
        for m in existing:
            m.is_primary = False
    media = ProductMedia(product_id=product_id, **data.model_dump())
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


def upload_media_file(
    db: Session,
    product_id: int,
    *,
    data: bytes,
    filename: str,
    content_type: str,
    variant_id: int | None = None,
    alt_text: str | None = None,
    is_primary: bool = False,
) -> ProductMedia:
    if db.get(Product, product_id) is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    if len(data) == 0 or len(data) > _MAX_UPLOAD_BYTES:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_FILE_SIZE",
            f"File must be between 1 byte and {_MAX_UPLOAD_BYTES} bytes",
        )
    if not any(content_type.startswith(prefix) for prefix in _ALLOWED_UPLOAD_PREFIXES):
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "UNSUPPORTED_MEDIA_TYPE",
            f"Unsupported content type '{content_type}'",
        )

    stored = get_storage_adapter().save(
        data=data,
        filename=filename,
        content_type=content_type,
        folder=f"products-{product_id}",
    )
    if is_primary:
        existing = db.execute(
            select(ProductMedia).where(
                ProductMedia.product_id == product_id, ProductMedia.is_primary.is_(True)
            )
        ).scalars()
        for m in existing:
            m.is_primary = False

    media_type = "video" if content_type.startswith("video/") else (
        "manual" if content_type == "application/pdf" else "image"
    )
    media = ProductMedia(
        product_id=product_id,
        variant_id=variant_id,
        storage_key=stored.storage_key,
        url=stored.url,
        media_type=media_type,
        alt_text=alt_text,
        is_primary=is_primary,
    )
    db.add(media)
    db.commit()
    db.refresh(media)
    return media


def delete_media(db: Session, media_id: int) -> None:
    media = db.get(ProductMedia, media_id)
    if media is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "MEDIA_NOT_FOUND", "Media not found")
    storage_key = media.storage_key
    db.delete(media)
    db.commit()
    if storage_key:
        get_storage_adapter().delete(storage_key)


def add_product_relation(
    db: Session,
    product_id: int,
    data: ProductRelationCreate,
) -> ProductRelation:
    if product_id == data.related_product_id:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_PRODUCT_RELATION",
            "A product cannot be related to itself",
        )
    source = db.get(Product, product_id)
    target = db.get(Product, data.related_product_id)
    if source is None or target is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "PRODUCT_NOT_FOUND", "Product not found")
    if data.relation_type == "addon" and target.product_type != "service":
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_ADDON_PRODUCT",
            "Add-on relations must target a service product",
        )

    dup = db.execute(
        select(ProductRelation.id).where(
            ProductRelation.product_id == product_id,
            ProductRelation.related_product_id == data.related_product_id,
            ProductRelation.relation_type == data.relation_type,
        )
    ).first()
    if dup is not None:
        raise AppError(
            status.HTTP_409_CONFLICT, "RELATION_EXISTS", "Product relation already exists"
        )

    rel = ProductRelation(
        product_id=product_id,
        related_product_id=data.related_product_id,
        relation_type=data.relation_type,
        sort_order=data.sort_order,
    )
    db.add(rel)
    db.commit()
    db.refresh(rel)
    return rel


def delete_product_relation(db: Session, product_id: int, relation_id: int) -> None:
    rel = db.execute(
        select(ProductRelation).where(
            ProductRelation.id == relation_id, ProductRelation.product_id == product_id
        )
    ).scalar_one_or_none()
    if rel is None:
        raise AppError(status.HTTP_404_NOT_FOUND, "RELATION_NOT_FOUND", "Relation not found")
    db.delete(rel)
    db.commit()


# ---------------------------------------------------------------------------
# Search, Typed Spec Filtering & Within-Category Comparison
# ---------------------------------------------------------------------------


def _parse_spec_filter(raw: str) -> tuple[str, str, str]:
    parts = raw.split(":", 2)
    if len(parts) == 2:
        code, value = parts
        op = "eq"
    elif len(parts) == 3:
        code, op, value = parts
    else:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SPEC_FILTER",
            f"Invalid spec filter '{raw}'. Expected 'code:op:value' or 'code:value'.",
        )
    if op not in {"eq", "gte", "lte", "in"}:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_SPEC_FILTER",
            f"Unsupported operator '{op}' in spec filter '{raw}'",
        )
    return code.strip(), op, value.strip()


def _build_spec_predicate(attr: AttributeDefinition, op: str, raw_value: str):
    if not attr.is_filterable:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "ATTRIBUTE_NOT_FILTERABLE",
            f"Attribute '{attr.code}' is not filterable",
        )
    dtype = attr.data_type
    if dtype == "integer":
        if op == "in":
            vals = [int(v.strip()) for v in raw_value.split(",") if v.strip()]
            cond = ProductAttributeValue.value_int.in_(vals)
        else:
            val = int(raw_value)
            cond = (
                ProductAttributeValue.value_int == val
                if op == "eq"
                else (
                    ProductAttributeValue.value_int >= val
                    if op == "gte"
                    else ProductAttributeValue.value_int <= val
                )
            )
    elif dtype == "decimal":
        if op == "in":
            vals = [Decimal(v.strip()) for v in raw_value.split(",") if v.strip()]
            cond = ProductAttributeValue.value_decimal.in_(vals)
        else:
            val = Decimal(raw_value)
            cond = (
                ProductAttributeValue.value_decimal == val
                if op == "eq"
                else (
                    ProductAttributeValue.value_decimal >= val
                    if op == "gte"
                    else ProductAttributeValue.value_decimal <= val
                )
            )
    elif dtype == "boolean":
        if op != "eq":
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_SPEC_FILTER",
                f"Boolean attribute '{attr.code}' only supports 'eq'",
            )
        val_bool = raw_value.lower() in {"true", "1"}
        cond = ProductAttributeValue.value_bool.is_(val_bool)
    else:
        if op == "in":
            vals = [v.strip() for v in raw_value.split(",") if v.strip()]
            cond = ProductAttributeValue.value_text.in_(vals)
        elif op == "eq":
            cond = ProductAttributeValue.value_text == raw_value
        else:
            raise AppError(
                status.HTTP_400_BAD_REQUEST,
                "INVALID_SPEC_FILTER",
                f"Text/enum attribute '{attr.code}' only supports 'eq' or 'in'",
            )

    return exists(
        select(1).where(
            ProductAttributeValue.product_id == Product.id,
            ProductAttributeValue.attribute_id == attr.id,
            cond,
        )
    )


def search_products(
    db: Session,
    *,
    q: str | None = None,
    category_slug: str | None = None,
    category_id: int | None = None,
    brand_slug: str | None = None,
    brand_id: int | None = None,
    product_type: str | None = None,
    min_price_minor: int | None = None,
    max_price_minor: int | None = None,
    specs: list[str] | None = None,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 20,
    active_only: bool = True,
) -> tuple[list[ProductSummary], int]:
    filters = []
    if active_only:
        filters.append(Product.is_active.is_(True))

    if q and q.strip():
        pattern = f"%{q.strip()}%"
        sku_match = exists(
            select(1).where(
                ProductVariant.product_id == Product.id,
                ProductVariant.sku.ilike(pattern),
            )
        )
        brand_match = exists(
            select(1).where(Brand.id == Product.brand_id, Brand.name.ilike(pattern))
        )
        filters.append(
            or_(
                Product.name.ilike(pattern),
                Product.short_description.ilike(pattern),
                Product.description.ilike(pattern),
                sku_match,
                brand_match,
            )
        )

    if category_slug:
        cat = db.execute(select(Category).where(Category.slug == category_slug)).scalar_one_or_none()
        if cat is None:
            return [], 0
        category_id = cat.id
    if category_id is not None:
        cat_ids = _get_category_and_descendant_ids(db, category_id)
        filters.append(Product.category_id.in_(cat_ids))

    if brand_slug:
        brand = db.execute(select(Brand).where(Brand.slug == brand_slug)).scalar_one_or_none()
        if brand is None:
            return [], 0
        brand_id = brand.id
    if brand_id is not None:
        filters.append(Product.brand_id == brand_id)

    if product_type:
        filters.append(Product.product_type == product_type)

    if min_price_minor is not None or max_price_minor is not None:
        v_conds = [ProductVariant.product_id == Product.id, ProductVariant.is_active.is_(True)]
        if min_price_minor is not None:
            v_conds.append(ProductVariant.price_minor >= min_price_minor)
        if max_price_minor is not None:
            v_conds.append(ProductVariant.price_minor <= max_price_minor)
        filters.append(exists(select(1).where(*v_conds)))

    if specs:
        parsed = [_parse_spec_filter(s) for s in specs]
        codes = {c for c, _, _ in parsed}
        attr_map = {
            a.code: a
            for a in db.execute(
                select(AttributeDefinition).where(AttributeDefinition.code.in_(codes))
            ).scalars()
        }
        for code, op, raw_value in parsed:
            attr = attr_map.get(code)
            if attr is None:
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "UNKNOWN_ATTRIBUTE_CODE",
                    f"Unknown filter attribute '{code}'",
                )
            try:
                filters.append(_build_spec_predicate(attr, op, raw_value))
            except (ValueError, InvalidOperation):
                raise AppError(
                    status.HTTP_400_BAD_REQUEST,
                    "INVALID_SPEC_FILTER",
                    f"Invalid value '{raw_value}' for attribute '{code}'",
                )

    total = int(db.execute(select(func.count(Product.id)).where(*filters)).scalar_one())

    min_price_subq = (
        select(func.min(ProductVariant.price_minor))
        .where(ProductVariant.product_id == Product.id, ProductVariant.is_active.is_(True))
        .correlate(Product)
        .scalar_subquery()
    )

    if sort == "price_asc":
        order_clauses = [asc(min_price_subq).nulls_last(), Product.id.asc()]
    elif sort == "price_desc":
        order_clauses = [desc(min_price_subq).nulls_last(), Product.id.desc()]
    elif sort == "name_asc":
        order_clauses = [Product.name.asc(), Product.id.asc()]
    else:
        order_clauses = [Product.created_at.desc(), Product.id.desc()]

    stmt = (
        select(Product)
        .where(*filters)
        .options(
            selectinload(Product.category),
            selectinload(Product.brand),
            selectinload(Product.variants),
            selectinload(Product.media),
        )
        .order_by(*order_clauses)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    products = list(db.execute(stmt).scalars())
    return [_serialize_summary(p) for p in products], total


def compare_products(db: Session, product_ids: list[int]) -> ProductComparisonResponse:
    store = settings_service.get_store_settings(db)
    if not (store.feature_flags or {}).get("comparison_enabled", True):
        raise AppError(
            status.HTTP_403_FORBIDDEN,
            "FEATURE_DISABLED",
            "Product comparison is disabled in store settings",
        )

    # Preserve requested order while deduplicating
    unique_ids = list(dict.fromkeys(product_ids))
    if len(unique_ids) < 2 or len(unique_ids) > 5:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "INVALID_COMPARISON_COUNT",
            "Compare between 2 and 5 distinct products",
        )

    products = list(
        db.execute(
            select(Product)
            .where(Product.id.in_(unique_ids), Product.is_active.is_(True))
            .options(
                selectinload(Product.category)
                .selectinload(Category.category_attributes)
                .selectinload(CategoryAttribute.attribute),
                selectinload(Product.brand),
                selectinload(Product.variants),
                selectinload(Product.media),
                selectinload(Product.attribute_values).selectinload(
                    ProductAttributeValue.attribute
                ),
            )
        ).scalars()
    )
    if len(products) != len(unique_ids):
        raise AppError(
            status.HTTP_404_NOT_FOUND,
            "PRODUCT_NOT_FOUND",
            "One or more products were not found or are inactive",
        )

    by_id = {p.id: p for p in products}
    ordered = [by_id[pid] for pid in unique_ids]

    category_ids = {p.category_id for p in ordered}
    if len(category_ids) != 1:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "COMPARISON_CATEGORY_MISMATCH",
            "All compared products must belong to the same category",
        )

    category = ordered[0].category
    if not category.compare_enabled:
        raise AppError(
            status.HTTP_400_BAD_REQUEST,
            "COMPARISON_DISABLED_FOR_CATEGORY",
            f"Comparison is disabled for category '{category.name}'",
        )

    # Collect comparable attributes ordered by category definition first, then any extras
    ordered_attrs: list[AttributeDefinition] = []
    seen_attr_ids: set[int] = set()
    for ca in sorted(category.category_attributes, key=lambda x: x.sort_order):
        if ca.attribute.is_comparable and ca.attribute_id not in seen_attr_ids:
            ordered_attrs.append(ca.attribute)
            seen_attr_ids.add(ca.attribute_id)

    for p in ordered:
        for av in p.attribute_values:
            if av.variant_id is None and av.attribute.is_comparable and av.attribute_id not in seen_attr_ids:
                ordered_attrs.append(av.attribute)
                seen_attr_ids.add(av.attribute_id)

    product_attr_lookup: dict[int, dict[int, Any]] = {}
    for p in ordered:
        vals: dict[int, Any] = {}
        for av in p.attribute_values:
            if av.variant_id is None:
                vals[av.attribute_id] = av.typed_value
        product_attr_lookup[p.id] = vals

    spec_rows: list[ComparisonSpecRow] = []
    for attr in ordered_attrs:
        values_map = {p.id: product_attr_lookup[p.id].get(attr.id) for p in ordered}
        unique_vals = {repr(v) for v in values_map.values()}
        spec_rows.append(
            ComparisonSpecRow(
                code=attr.code,
                name=attr.name,
                data_type=attr.data_type,
                unit=attr.unit,
                values_by_product_id=values_map,
                differs=len(unique_vals) > 1,
            )
        )

    return ProductComparisonResponse(
        category=CategoryBrief.model_validate(category),
        products=[_serialize_summary(p) for p in ordered],
        specs=spec_rows,
    )
