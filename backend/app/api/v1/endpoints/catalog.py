from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, Query, UploadFile, status

from app.api.dependencies import (
    ClientIp,
    DbSession,
    Pagination,
    RequestId,
    require_permission,
)
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.catalog import (
    AttributeDefinitionCreate,
    AttributeDefinitionRead,
    AttributeDefinitionUpdate,
    BrandCreate,
    BrandRead,
    BrandUpdate,
    CategoryAttributeBind,
    CategoryRead,
    CategoryCreate,
    CategoryUpdate,
    MediaCreate,
    MediaRead,
    ProductAttributeInput,
    ProductComparisonResponse,
    ProductCreate,
    ProductDetail,
    ProductRelationCreate,
    ProductSummary,
    ProductUpdate,
    VariantCreate,
    VariantRead,
    VariantUpdate,
)
from app.schemas.common import PaginatedResponse, paginate
from app.services import catalog_service

router = APIRouter()


# ---------------------------------------------------------------------------
# Public Storefront Catalog
# ---------------------------------------------------------------------------


@router.get("/catalog/categories", response_model=list[CategoryRead])
def list_categories(db: DbSession):
    return catalog_service.list_categories(db, active_only=True)


@router.get("/catalog/categories/{slug}", response_model=CategoryRead)
def get_category(slug: str, db: DbSession):
    return catalog_service.get_category_by_slug(db, slug, active_only=True)


@router.get("/catalog/categories/{slug}/filters", response_model=list[AttributeDefinitionRead])
def get_category_filters(slug: str, db: DbSession):
    return catalog_service.get_category_filters(db, slug)


@router.get("/catalog/brands", response_model=list[BrandRead])
def list_brands(db: DbSession):
    return catalog_service.list_brands(db, active_only=True)


@router.get("/catalog/products", response_model=PaginatedResponse[ProductSummary])
def search_products(
    db: DbSession,
    pagination: Pagination,
    q: str | None = Query(default=None),
    category_slug: str | None = Query(default=None),
    category_id: int | None = Query(default=None),
    brand_slug: str | None = Query(default=None),
    brand_id: int | None = Query(default=None),
    product_type: str | None = Query(default=None),
    min_price_minor: int | None = Query(default=None, ge=0),
    max_price_minor: int | None = Query(default=None, ge=0),
    spec: list[str] | None = Query(
        default=None,
        description="Repeatable typed spec filter: `code:op:value` (ops: eq, gte, lte, in)",
    ),
    sort: str = Query(default="newest", pattern="^(newest|price_asc|price_desc|name_asc)$"),
):
    items, total = catalog_service.search_products(
        db,
        q=q,
        category_slug=category_slug,
        category_id=category_id,
        brand_slug=brand_slug,
        brand_id=brand_id,
        product_type=product_type,
        min_price_minor=min_price_minor,
        max_price_minor=max_price_minor,
        specs=spec,
        sort=sort,
        page=pagination.page,
        page_size=pagination.page_size,
        active_only=True,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.get("/catalog/compare", response_model=ProductComparisonResponse)
def compare_products(
    db: DbSession,
    product_ids: list[int] = Query(min_length=2, max_length=5),
):
    """Compare 2 to 5 products within the same category side by side."""
    return catalog_service.compare_products(db, product_ids)


@router.get("/catalog/products/{slug_or_id}", response_model=ProductDetail)
def get_product(slug_or_id: str, db: DbSession):
    if slug_or_id.isdigit():
        return catalog_service.get_product_detail(db, product_id=int(slug_or_id), active_only=True)
    return catalog_service.get_product_detail(db, slug=slug_or_id, active_only=True)


# ---------------------------------------------------------------------------
# Admin Catalog Management
# ---------------------------------------------------------------------------


@router.post(
    "/admin/catalog/brands",
    response_model=BrandRead,
    status_code=status.HTTP_201_CREATED,
)
def create_brand(
    body: BrandCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.create_brand(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/catalog/brands/{brand_id}", response_model=BrandRead)
def update_brand(
    brand_id: int,
    body: BrandUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.update_brand(
        db, brand_id, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.get(
    "/admin/catalog/attributes",
    response_model=list[AttributeDefinitionRead],
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
def list_attributes_admin(db: DbSession):
    return catalog_service.list_attribute_definitions(db)


@router.post(
    "/admin/catalog/attributes",
    response_model=AttributeDefinitionRead,
    status_code=status.HTTP_201_CREATED,
)
def create_attribute(
    body: AttributeDefinitionCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.create_attribute_definition(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch(
    "/admin/catalog/attributes/{attribute_id}",
    response_model=AttributeDefinitionRead,
)
def update_attribute(
    attribute_id: int,
    body: AttributeDefinitionUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.update_attribute_definition(
        db,
        attribute_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post(
    "/admin/catalog/categories",
    response_model=CategoryRead,
    status_code=status.HTTP_201_CREATED,
)
def create_category(
    body: CategoryCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.create_category(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/catalog/categories/{category_id}", response_model=CategoryRead)
def update_category(
    category_id: int,
    body: CategoryUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.update_category(
        db,
        category_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.put(
    "/admin/catalog/categories/{category_id}/attributes",
    response_model=CategoryRead,
)
def set_category_attributes(
    category_id: int,
    body: list[CategoryAttributeBind],
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.set_category_attributes(
        db,
        category_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post(
    "/admin/catalog/products",
    response_model=ProductDetail,
    status_code=status.HTTP_201_CREATED,
)
def create_product(
    body: ProductCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.create_product(
        db, body, actor_user_id=caller.id, ip_address=ip_address, request_id=request_id
    )


@router.patch("/admin/catalog/products/{product_id}", response_model=ProductDetail)
def update_product(
    product_id: int,
    body: ProductUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.update_product(
        db,
        product_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.put("/admin/catalog/products/{product_id}/attributes", response_model=ProductDetail)
def set_product_attributes(
    product_id: int,
    body: list[ProductAttributeInput],
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.replace_product_attributes(
        db,
        product_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post(
    "/admin/catalog/products/{product_id}/variants",
    response_model=VariantRead,
    status_code=status.HTTP_201_CREATED,
)
def create_variant(
    product_id: int,
    body: VariantCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.add_variant(
        db,
        product_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.patch("/admin/catalog/variants/{variant_id}", response_model=VariantRead)
def update_variant(
    variant_id: int,
    body: VariantUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.CATALOG_MANAGE))],
    ip_address: ClientIp,
    request_id: RequestId,
):
    return catalog_service.update_variant(
        db,
        variant_id,
        body,
        actor_user_id=caller.id,
        ip_address=ip_address,
        request_id=request_id,
    )


@router.post(
    "/admin/catalog/products/{product_id}/media",
    response_model=MediaRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
def add_product_media(product_id: int, body: MediaCreate, db: DbSession):
    return catalog_service.add_media_url(db, product_id, body)


@router.post(
    "/admin/catalog/products/{product_id}/media/upload",
    response_model=MediaRead,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
async def upload_product_media(
    product_id: int,
    db: DbSession,
    file: UploadFile = File(...),
    variant_id: int | None = Form(default=None),
    alt_text: str | None = Form(default=None),
    is_primary: bool = Form(default=False),
):
    raw = await file.read()
    return catalog_service.upload_media_file(
        db,
        product_id,
        data=raw,
        filename=file.filename or "upload.bin",
        content_type=file.content_type or "application/octet-stream",
        variant_id=variant_id,
        alt_text=alt_text,
        is_primary=is_primary,
    )


@router.delete(
    "/admin/catalog/media/{media_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
def delete_product_media(media_id: int, db: DbSession) -> None:
    catalog_service.delete_media(db, media_id)


@router.post(
    "/admin/catalog/products/{product_id}/relations",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
def add_product_relation(product_id: int, body: ProductRelationCreate, db: DbSession):
    rel = catalog_service.add_product_relation(db, product_id, body)
    return {
        "id": rel.id,
        "product_id": rel.product_id,
        "related_product_id": rel.related_product_id,
        "relation_type": rel.relation_type,
        "sort_order": rel.sort_order,
    }


@router.delete(
    "/admin/catalog/products/{product_id}/relations/{relation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_permission(Permission.CATALOG_MANAGE))],
)
def delete_product_relation(product_id: int, relation_id: int, db: DbSession) -> None:
    catalog_service.delete_product_relation(db, product_id, relation_id)
