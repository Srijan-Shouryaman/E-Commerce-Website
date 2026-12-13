# Import every model so SQLAlchemy registers them on Base.metadata.
from app.models.address import Address
from app.models.audit_log import AuditLog
from app.models.brand import Brand
from app.models.cart import Cart, CartItem, WishlistItem
from app.models.category import AttributeDefinition, Category, CategoryAttribute
from app.models.customer_profile import CustomerProfile
from app.models.fulfillment import ReturnItem, ReturnRequest, Shipment
from app.models.idempotency_key import IdempotencyKey
from app.models.inventory import (
    InventoryAdjustment,
    InventoryItem,
    SerialNumber,
    StockReservation,
)
from app.models.job import Job
from app.models.order import (
    Invoice,
    Order,
    OrderItem,
    OrderItemSerial,
    OrderStatusHistory,
)
from app.models.payment import Payment, PaymentTransaction
from app.models.permission import Permission
from app.models.pricing import Coupon, CouponRedemption, TaxRule
from app.models.product import (
    Product,
    ProductAttributeValue,
    ProductMedia,
    ProductRelation,
    ProductVariant,
)
from app.models.rate_limit_entry import RateLimitEntry
from app.models.refresh_session import RefreshSession
from app.models.review import Review
from app.models.role import Role
from app.models.shipping import ShippingRate, ShippingZone
from app.models.store_setting import StoreSetting
from app.models.user import User
from app.models.vendor import Vendor
from app.models.warranty import Warranty, WarrantyClaim

__all__ = [
    "Address",
    "AttributeDefinition",
    "AuditLog",
    "Brand",
    "Cart",
    "CartItem",
    "Category",
    "CategoryAttribute",
    "Coupon",
    "CouponRedemption",
    "CustomerProfile",
    "IdempotencyKey",
    "InventoryAdjustment",
    "InventoryItem",
    "Invoice",
    "Job",
    "Order",
    "OrderItem",
    "OrderItemSerial",
    "OrderStatusHistory",
    "Payment",
    "PaymentTransaction",
    "Permission",
    "Product",
    "ProductAttributeValue",
    "ProductMedia",
    "ProductRelation",
    "ProductVariant",
    "RateLimitEntry",
    "RefreshSession",
    "Review",
    "Role",
    "SerialNumber",
    "Shipment",
    "ShippingRate",
    "ShippingZone",
    "StockReservation",
    "StoreSetting",
    "TaxRule",
    "User",
    "Vendor",
    "Warranty",
    "WarrantyClaim",
    "WishlistItem",
]
