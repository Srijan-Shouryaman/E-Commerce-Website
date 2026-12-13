from fastapi import APIRouter

from app.api.v1.endpoints import (
    audit,
    auth,
    cart,
    catalog,
    customers,
    fulfillment,
    health,
    inventory,
    orders,
    pricing,
    reports,
    reviews,
    settings,
    shipping,
    users,
    warranties,
)

api_router = APIRouter()

api_router.include_router(health.router, tags=["health"])
api_router.include_router(auth.router, prefix="/auth", tags=["auth"])
api_router.include_router(users.router, prefix="/users", tags=["users"])
api_router.include_router(settings.router, tags=["settings"])
api_router.include_router(audit.router, prefix="/admin/audit-logs", tags=["admin-audit"])
api_router.include_router(customers.router, tags=["customers"])
api_router.include_router(catalog.router, tags=["catalog"])
api_router.include_router(inventory.router, tags=["inventory"])
api_router.include_router(pricing.router, tags=["pricing"])
api_router.include_router(cart.router, tags=["cart-wishlist"])
api_router.include_router(shipping.router, tags=["shipping"])
api_router.include_router(orders.router, tags=["orders-payments"])
api_router.include_router(fulfillment.router, tags=["fulfillment-returns"])
api_router.include_router(warranties.router, tags=["warranties"])
api_router.include_router(reviews.router, tags=["reviews"])
api_router.include_router(reports.router, tags=["admin-reports-jobs"])
