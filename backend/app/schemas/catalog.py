from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AttributeDataType = Literal["string", "integer", "decimal", "boolean", "enum"]
ProductType = Literal["physical", "digital", "service"]
RelationType = Literal["compatible_accessory", "related", "addon"]


class BrandCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=120)
    logo_url: str | None = Field(default=None, max_length=500)
    is_active: bool = True


class BrandUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=120)
    logo_url: str | None = Field(default=None, max_length=500)
    is_active: bool | None = None


class BrandRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    slug: str
    logo_url: str | None
    is_active: bool


class AttributeDefinitionCreate(BaseModel):
    code: str = Field(min_length=1, max_length=80, pattern=r"^[a-z][a-z0-9_]*$")
    name: str = Field(min_length=1, max_length=120)
    data_type: AttributeDataType
    unit: str | None = Field(default=None, max_length=30)
    allowed_values: list[str] | None = None
    is_filterable: bool = True
    is_comparable: bool = True
    is_variant_axis: bool = False


class AttributeDefinitionUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    unit: str | None = Field(default=None, max_length=30)
    allowed_values: list[str] | None = None
    is_filterable: bool | None = None
    is_comparable: bool | None = None
    is_variant_axis: bool | None = None


class AttributeDefinitionRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    data_type: str
    unit: str | None
    allowed_values: list[Any] | None
    is_filterable: bool
    is_comparable: bool
    is_variant_axis: bool


class CategoryAttributeBind(BaseModel):
    attribute_id: int
    is_required: bool = False
    sort_order: int = 0


class CategoryAttributeRead(BaseModel):
    attribute: AttributeDefinitionRead
    is_required: bool
    sort_order: int


class CategoryCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=120)
    parent_id: int | None = None
    description: str | None = None
    is_active: bool = True
    sort_order: int = 0
    compare_enabled: bool = True


class CategoryUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    slug: str | None = Field(default=None, max_length=120)
    parent_id: int | None = None
    description: str | None = None
    is_active: bool | None = None
    sort_order: int | None = None
    compare_enabled: bool | None = None


class CategoryBrief(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    parent_id: int | None
    name: str
    slug: str
    is_active: bool
    sort_order: int
    compare_enabled: bool


class CategoryRead(CategoryBrief):
    description: str | None
    attributes: list[CategoryAttributeRead] = []


class ProductAttributeInput(BaseModel):
    attribute_code: str = Field(min_length=1, max_length=80)
    value: Any
    variant_id: int | None = None


class ProductAttributeRead(BaseModel):
    attribute_id: int
    code: str
    name: str
    data_type: str
    unit: str | None
    value: Any
    variant_id: int | None = None


class VariantCreate(BaseModel):
    sku: str = Field(min_length=1, max_length=100)
    barcode: str | None = Field(default=None, max_length=100)
    title: str = Field(min_length=1, max_length=200)
    price_minor: int = Field(ge=0)
    compare_at_price_minor: int | None = Field(default=None, ge=0)
    cost_minor: int | None = Field(default=None, ge=0)
    weight_grams: int = Field(default=0, ge=0)
    is_active: bool = True
    option_values: dict[str, Any] = Field(default_factory=dict)


class VariantUpdate(BaseModel):
    sku: str | None = Field(default=None, min_length=1, max_length=100)
    barcode: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    price_minor: int | None = Field(default=None, ge=0)
    compare_at_price_minor: int | None = Field(default=None, ge=0)
    cost_minor: int | None = Field(default=None, ge=0)
    weight_grams: int | None = Field(default=None, ge=0)
    is_active: bool | None = None
    option_values: dict[str, Any] | None = None


class VariantRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    sku: str
    barcode: str | None
    title: str
    price_minor: int
    compare_at_price_minor: int | None
    weight_grams: int
    is_active: bool
    option_values: dict[str, Any]


class MediaCreate(BaseModel):
    url: str = Field(min_length=1, max_length=1000)
    variant_id: int | None = None
    media_type: str = Field(default="image", max_length=30)
    alt_text: str | None = Field(default=None, max_length=255)
    sort_order: int = 0
    is_primary: bool = False


class MediaRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    product_id: int
    variant_id: int | None
    url: str
    media_type: str
    alt_text: str | None
    sort_order: int
    is_primary: bool


class ProductRelationCreate(BaseModel):
    related_product_id: int
    relation_type: RelationType
    sort_order: int = 0


class RelatedProductBrief(BaseModel):
    relation_id: int
    relation_type: str
    product_id: int
    name: str
    slug: str
    product_type: str
    service_kind: str | None
    extra_warranty_months: int
    min_price_minor: int | None
    primary_image_url: str | None
    default_variant_id: int | None


class ProductCreate(BaseModel):
    name: str = Field(min_length=1, max_length=255)
    slug: str | None = Field(default=None, max_length=255)
    category_id: int
    brand_id: int | None = None
    vendor_id: int | None = None
    product_type: ProductType = "physical"
    short_description: str | None = Field(default=None, max_length=500)
    description: str | None = None
    is_active: bool = True
    requires_serial: bool = False
    warranty_months: int = Field(default=0, ge=0, le=120)
    return_window_days: int = Field(default=0, ge=0, le=365)
    service_kind: str | None = Field(default=None, max_length=50)
    extra_warranty_months: int = Field(default=0, ge=0, le=120)
    tax_class_code: str = Field(default="standard", max_length=50)
    digital_delivery_meta: dict[str, Any] | None = None
    variants: list[VariantCreate] = Field(default_factory=list)
    attributes: list[ProductAttributeInput] = Field(default_factory=list)


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255)
    slug: str | None = Field(default=None, max_length=255)
    category_id: int | None = None
    brand_id: int | None = None
    product_type: ProductType | None = None
    short_description: str | None = Field(default=None, max_length=500)
    description: str | None = None
    is_active: bool | None = None
    requires_serial: bool | None = None
    warranty_months: int | None = Field(default=None, ge=0, le=120)
    return_window_days: int | None = Field(default=None, ge=0, le=365)
    service_kind: str | None = Field(default=None, max_length=50)
    extra_warranty_months: int | None = Field(default=None, ge=0, le=120)
    tax_class_code: str | None = Field(default=None, max_length=50)
    digital_delivery_meta: dict[str, Any] | None = None


class ProductSummary(BaseModel):
    id: int
    name: str
    slug: str
    product_type: str
    short_description: str | None
    is_active: bool
    requires_serial: bool
    warranty_months: int
    return_window_days: int
    category: CategoryBrief
    brand: BrandRead | None
    min_price_minor: int | None
    max_price_minor: int | None
    primary_image_url: str | None
    variant_count: int


class ProductDetail(ProductSummary):
    vendor_id: int
    description: str | None
    service_kind: str | None
    extra_warranty_months: int
    tax_class_code: str
    created_at: datetime
    updated_at: datetime
    variants: list[VariantRead]
    attributes: list[ProductAttributeRead]
    media: list[MediaRead]
    compatible_accessories: list[RelatedProductBrief]
    related_products: list[RelatedProductBrief]
    addons: list[RelatedProductBrief]


class ComparisonSpecRow(BaseModel):
    code: str
    name: str
    data_type: str
    unit: str | None
    values_by_product_id: dict[int, Any]
    differs: bool


class ProductComparisonResponse(BaseModel):
    category: CategoryBrief
    products: list[ProductSummary]
    specs: list[ComparisonSpecRow]
