from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.concurrency import run_in_threadpool

from app.core.config import settings
from app.db.base import Base
from app.db.seed import seed_rbac
from app.db.session import SessionLocal, engine

from app.models import permission as _permission
from app.models import refresh_session as _refresh_session
from app.models import role as _role
from app.models import user as _user
from app.api.v1.router import api_router


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    def initialize_database() -> None:
        Base.metadata.create_all(bind=engine)
        with SessionLocal() as db:
            seed_rbac(db)

    await run_in_threadpool(initialize_database)
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title=settings.PROJECT_NAME,
        version=settings.VERSION,
        lifespan=lifespan,
    )
    app.include_router(api_router, prefix=settings.API_V1_PREFIX)
    return app


app = create_app()
