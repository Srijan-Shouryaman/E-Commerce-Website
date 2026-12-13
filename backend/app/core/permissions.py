from enum import Enum


class Permission(str, Enum):
    # Users & RBAC (existing)
    USERS_READ = "users:read"
    USERS_CREATE = "users:create"
    USERS_UPDATE = "users:update"
    USERS_DELETE = "users:delete"
    ROLES_UPDATE = "roles:update"

    # Store configuration & audit
    SETTINGS_READ = "settings:read"
    SETTINGS_MANAGE = "settings:manage"
    AUDIT_READ = "audit:read"
    REPORTS_READ = "reports:read"

    # Customers
    CUSTOMERS_MANAGE = "customers:manage"

    # Catalog & pricing
    CATALOG_MANAGE = "catalog:manage"
    PRICING_MANAGE = "pricing:manage"

    # Inventory & serials
    INVENTORY_READ = "inventory:read"
    INVENTORY_MANAGE = "inventory:manage"

    # Orders, payments, shipping, returns, warranty
    ORDERS_READ = "orders:read"
    ORDERS_MANAGE = "orders:manage"
    PAYMENTS_READ = "payments:read"
    PAYMENTS_MANAGE = "payments:manage"
    SHIPPING_MANAGE = "shipping:manage"
    RETURNS_READ = "returns:read"
    RETURNS_MANAGE = "returns:manage"
    WARRANTY_READ = "warranty:read"
    WARRANTY_MANAGE = "warranty:manage"

    # Reviews moderation
    REVIEWS_MODERATE = "reviews:moderate"


ROLES: dict[str, list[Permission]] = {
    "admin": list(Permission),
    "manager": [
        Permission.USERS_READ,
        Permission.USERS_CREATE,
        Permission.USERS_UPDATE,
        Permission.SETTINGS_READ,
        Permission.AUDIT_READ,
        Permission.REPORTS_READ,
        Permission.CUSTOMERS_MANAGE,
        Permission.CATALOG_MANAGE,
        Permission.PRICING_MANAGE,
        Permission.INVENTORY_READ,
        Permission.INVENTORY_MANAGE,
        Permission.ORDERS_READ,
        Permission.ORDERS_MANAGE,
        Permission.PAYMENTS_READ,
        Permission.PAYMENTS_MANAGE,
        Permission.SHIPPING_MANAGE,
        Permission.RETURNS_READ,
        Permission.RETURNS_MANAGE,
        Permission.WARRANTY_READ,
        Permission.WARRANTY_MANAGE,
        Permission.REVIEWS_MODERATE,
    ],
    "warehouse": [
        Permission.INVENTORY_READ,
        Permission.INVENTORY_MANAGE,
        Permission.ORDERS_READ,
        Permission.ORDERS_MANAGE,
        Permission.SHIPPING_MANAGE,
        Permission.RETURNS_READ,
        Permission.RETURNS_MANAGE,
    ],
    "support": [
        Permission.USERS_READ,
        Permission.CUSTOMERS_MANAGE,
        Permission.ORDERS_READ,
        Permission.PAYMENTS_READ,
        Permission.RETURNS_READ,
        Permission.RETURNS_MANAGE,
        Permission.WARRANTY_READ,
        Permission.WARRANTY_MANAGE,
        Permission.REVIEWS_MODERATE,
    ],
    # Self-registered shoppers: no global admin permissions; endpoints enforce ownership.
    "customer": [],
    # Legacy default role kept for backward compatibility; does not expose user directory.
    "user": [],
}
