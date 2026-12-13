from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

# Set test environment defaults BEFORE importing app modules
TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+psycopg://postgres:postgres@localhost:5433/store_test",
)
os.environ["DATABASE_URL"] = TEST_DATABASE_URL
os.environ.setdefault("SECRET_KEY", "test-secret-key-at-least-32-characters-long-12345")
os.environ["REFRESH_COOKIE_ENABLED"] = "false"
os.environ["COOKIE_SECURE"] = "false"
os.environ["RATE_LIMIT_ENABLED"] = "false"

from alembic import command
from alembic.config import Config as AlembicConfig
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.rate_limit import get_rate_limiter_backend, set_rate_limiter_backend
from app.core.security import create_access_token, hash_password
from app.db.base import Base
from app.db.seed import seed_platform_defaults, seed_rbac
from app.db.session import SessionLocal, engine
from app.main import create_app
from app.models.customer_profile import CustomerProfile
from app.models.role import Role
from app.models.user import User

BACKEND_DIR = Path(__file__).resolve().parents[1]


def _run_migrations() -> None:
    alembic_cfg = AlembicConfig(str(BACKEND_DIR / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(BACKEND_DIR / "alembic"))
    alembic_cfg.set_main_option("sqlalchemy.url", TEST_DATABASE_URL)
    command.upgrade(alembic_cfg, "head")


@pytest.fixture(scope="session", autouse=True)
def migrate_test_db() -> Iterator[None]:
    _run_migrations()
    yield
    engine.dispose()


@pytest.fixture(autouse=True)
def reset_database() -> Iterator[None]:
    """Truncate all application tables and re-seed RBAC + platform defaults before each test."""
    table_names = [table.name for table in Base.metadata.sorted_tables]
    if table_names:
        joined = ", ".join(f'"{name}"' for name in table_names)
        with engine.begin() as conn:
            conn.execute(text(f"TRUNCATE TABLE {joined} RESTART IDENTITY CASCADE"))

    with SessionLocal() as db:
        seed_rbac(db)
        seed_platform_defaults(db)

    settings.RATE_LIMIT_ENABLED = False
    settings.REFRESH_COOKIE_ENABLED = False
    set_rate_limiter_backend(None)
    get_rate_limiter_backend().reset()
    yield
    settings.RATE_LIMIT_ENABLED = False
    settings.REFRESH_COOKIE_ENABLED = False
    set_rate_limiter_backend(None)


@pytest.fixture()
def db() -> Iterator[Session]:
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app = create_app()
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def make_user(db: Session):
    def _make_user(
        email: str,
        password: str = "Password123!",
        *,
        full_name: str = "Test User",
        roles: list[str] | None = None,
        is_superuser: bool = False,
        is_active: bool = True,
        with_profile: bool = True,
    ) -> User:
        role_rows: list[Role] = []
        if roles:
            role_rows = list(
                db.execute(select(Role).where(Role.name.in_(roles))).scalars()
            )
        user = User(
            email=email.strip().lower(),
            full_name=full_name,
            hashed_password=hash_password(password),
            is_superuser=is_superuser,
            is_active=is_active,
            roles=role_rows,
        )
        db.add(user)
        db.flush()
        if with_profile:
            db.add(CustomerProfile(user_id=user.id))
        db.commit()
        db.refresh(user)
        return user

    return _make_user


def bearer_headers(user: User) -> dict[str, str]:
    token = create_access_token(user.id)
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin_user(make_user) -> User:
    return make_user("admin@store.test", roles=["admin"], is_superuser=True, full_name="Admin")


@pytest.fixture()
def admin_headers(admin_user: User) -> dict[str, str]:
    return bearer_headers(admin_user)


@pytest.fixture()
def manager_user(make_user) -> User:
    return make_user("manager@store.test", roles=["manager"], full_name="Manager")


@pytest.fixture()
def manager_headers(manager_user: User) -> dict[str, str]:
    return bearer_headers(manager_user)


@pytest.fixture()
def warehouse_user(make_user) -> User:
    return make_user("warehouse@store.test", roles=["warehouse"], full_name="Warehouse Staff")


@pytest.fixture()
def warehouse_headers(warehouse_user: User) -> dict[str, str]:
    return bearer_headers(warehouse_user)


@pytest.fixture()
def support_user(make_user) -> User:
    return make_user("support@store.test", roles=["support"], full_name="Support Agent")


@pytest.fixture()
def support_headers(support_user: User) -> dict[str, str]:
    return bearer_headers(support_user)


@pytest.fixture()
def customer_user(make_user) -> User:
    return make_user("customer@store.test", roles=["customer"], full_name="Shopper One")


@pytest.fixture()
def customer_headers(customer_user: User) -> dict[str, str]:
    return bearer_headers(customer_user)
