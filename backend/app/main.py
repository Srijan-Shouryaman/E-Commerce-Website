from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from fastapi import FastAPI
from sqlalchemy import inspect
from starlette.concurrency import run_in_threadpool

from app.api.v1.router import api_router
from app.core.config import settings
from app.core.errors import register_exception_handlers
from app.core.middleware import RequestContextMiddleware
from app.db.seed import seed_platform_defaults, seed_rbac
from app.db.session import SessionLocal, engine
from app.jobs.queue import register_event_hooks
import app.models  # noqa: F401 - register all SQLAlchemy models on Base.metadata

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    def initialize_defaults() -> None:
        table_names = set(inspect(engine).get_table_names())
        required = {"permissions", "roles", "vendors", "store_settings"}
        if not required.issubset(table_names):
            logger.warning(
                "Database tables missing (%s). Run `alembic upgrade head` before starting.",
                sorted(required - table_names),
            )
            return
        with SessionLocal() as db:
            seed_rbac(db)
            seed_platform_defaults(db)

    await run_in_threadpool(initialize_defaults)
    yield


OPENAPI_TAGS = [
    {"name": "health", "description": "Liveness and database readiness probes."},
    {"name": "auth", "description": "Registration, OAuth2 login, rotating refresh sessions, logout."},
    {"name": "users", "description": "RBAC-protected user management."},
    {"name": "settings", "description": "Store currency, tax, COD rules, and feature toggles."},
    {"name": "catalog", "description": "Generic categories, typed specs, variants, search, comparison, relations."},
    {"name": "inventory", "description": "Row-locked stock, expiring checkout holds, serial/IMEI tracking."},
    {"name": "pricing", "description": "Region/class tax rules and discount coupons."},
    {"name": "cart-wishlist", "description": "Guest & logged-in carts, add-ons, merge-on-login, wishlist."},
    {"name": "customers", "description": "Customer profiles, addresses, and admin COD risk controls."},
    {"name": "shipping", "description": "Serviceable delivery zones, rates, and quotes."},
    {"name": "orders-payments", "description": "Idempotent COD checkout, serial-on-pack, cash collection, refunds, invoices."},
    {"name": "fulfillment-returns", "description": "Shipments, refused deliveries, returns, and replacements."},
    {"name": "warranties", "description": "Warranty activation, lookup, and claim resolution."},
    {"name": "reviews", "description": "Verified-purchase product reviews and moderation."},
    {"name": "admin-reports-jobs", "description": "Sales analytics reports and PostgreSQL notification job queue."},
    {"name": "admin-audit", "description": "Append-only administrative audit logs."},
]


def create_app() -> FastAPI:
    register_event_hooks()
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        description=(
            "Generic, data-driven e-commerce backend built on FastAPI, SQLAlchemy 2, and PostgreSQL. "
            "Configured out-of-the-box for electronics retail (typed specs, comparison, IMEI/serial tracking, "
            "warranties, COD anti-fraud controls, returns/replacements, and JSON+PDF invoices)."
        ),
        openapi_tags=OPENAPI_TAGS,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app


app = create_app()
