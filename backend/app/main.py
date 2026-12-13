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


def create_app() -> FastAPI:
    register_event_hooks()
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app


app = create_app()
