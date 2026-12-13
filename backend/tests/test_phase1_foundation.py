from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient
import pytest
from sqlalchemy.orm import Session

from app.adapters.notifications import ConsoleEmailAdapter, ConsoleSmsAdapter, EmailMessage, SmsMessage
from app.adapters.storage import LocalStorageAdapter
from app.core.config import settings
from app.core.errors import AppError
from app.core.rate_limit import PostgresRateLimiter, set_rate_limiter_backend
from app.models.customer_profile import CustomerProfile
from app.services import idempotency_service


def test_health_and_readiness(client: TestClient):
    res = client.get("/api/v1/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    assert "X-Request-ID" in res.headers

    ready = client.get("/api/v1/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready"}


def test_public_registration_assigns_customer_role_and_creates_profile(
    client: TestClient, db: Session
):
    res = client.post(
        "/api/v1/auth/register",
        json={
            "email": "newshopper@example.com",
            "password": "StrongPassword123!",
            "full_name": "Aarav Sharma",
            "phone": "+919876543210",
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert body["email"] == "newshopper@example.com"
    assert [r["name"] for r in body["roles"]] == ["customer"]

    profile = db.get(CustomerProfile, body["id"])
    assert profile is not None
    assert profile.phone == "+919876543210"
    assert profile.cod_blocked is False

    # Duplicate email returns unified 409 error envelope
    dup = client.post(
        "/api/v1/auth/register",
        json={"email": "newshopper@example.com", "password": "StrongPassword123!"},
    )
    assert dup.status_code == 409
    err = dup.json()["error"]
    assert err["code"] == "CONFLICT"
    assert err["request_id"]


def test_login_refresh_rotation_reuse_detection_and_logout(client: TestClient):
    client.post(
        "/api/v1/auth/register",
        json={"email": "rotator@example.com", "password": "StrongPassword123!"},
    )
    login_res = client.post(
        "/api/v1/auth/login",
        data={"username": "rotator@example.com", "password": "StrongPassword123!"},
    )
    assert login_res.status_code == 200
    tokens1 = login_res.json()
    assert tokens1["access_token"]
    assert tokens1["refresh_token"]

    me = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens1['access_token']}"},
    )
    assert me.status_code == 200
    assert me.json()["email"] == "rotator@example.com"

    # Rotate refresh token
    ref1 = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens1["refresh_token"]},
    )
    assert ref1.status_code == 200
    tokens2 = ref1.json()
    assert tokens2["refresh_token"] != tokens1["refresh_token"]

    # Second rotation advances current_jti so tokens1 is no longer even previous_jti
    ref2 = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens2["refresh_token"]},
    )
    assert ref2.status_code == 200
    tokens3 = ref2.json()

    # Replaying tokens1 triggers reuse detection and invalidates session
    reuse = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens1["refresh_token"]},
    )
    assert reuse.status_code == 401
    assert reuse.json()["error"]["code"] == "UNAUTHORIZED"

    # Even tokens3 is now revoked because the session family was deleted
    after = client.post(
        "/api/v1/auth/refresh",
        json={"refresh_token": tokens3["refresh_token"]},
    )
    assert after.status_code == 401


def test_rbac_blocks_customer_and_legacy_user_from_users_directory(
    client: TestClient, make_user, admin_headers, manager_headers, customer_headers
):
    from tests.conftest import bearer_headers

    legacy_user = make_user("legacy@store.test", roles=["user"])
    legacy_headers = bearer_headers(legacy_user)

    # Customer cannot list users
    res_cust = client.get("/api/v1/users", headers=customer_headers)
    assert res_cust.status_code == 403
    assert res_cust.json()["error"]["code"] == "FORBIDDEN"

    # Legacy `user` role also has no users:read
    res_legacy = client.get("/api/v1/users", headers=legacy_headers)
    assert res_legacy.status_code == 403

    # Admin and manager can list users (paginated)
    res_admin = client.get("/api/v1/users?page=1&page_size=2", headers=admin_headers)
    assert res_admin.status_code == 200
    data = res_admin.json()
    assert set(data.keys()) == {"items", "total", "page", "page_size", "pages"}
    assert data["page"] == 1
    assert data["page_size"] == 2
    assert data["total"] >= 3
    assert len(data["items"]) == 2

    res_mgr = client.get("/api/v1/users", headers=manager_headers)
    assert res_mgr.status_code == 200


def test_consistent_validation_error_format(client: TestClient):
    res = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "short"},
    )
    assert res.status_code == 422
    err = res.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert err["message"] == "Validation failed"
    assert isinstance(err["details"], list)
    assert len(err["details"]) >= 2
    assert err["request_id"] == res.headers["X-Request-ID"]


def test_rate_limiting_memory_and_postgres_backends(client: TestClient):
    settings.RATE_LIMIT_ENABLED = True
    # /auth/register has limit=10 per 60s
    for i in range(10):
        res = client.post(
            "/api/v1/auth/register",
            json={"email": f"rl_mem_{i}@example.com", "password": "StrongPassword123!"},
        )
        assert res.status_code == 201

    blocked = client.post(
        "/api/v1/auth/register",
        json={"email": "rl_mem_over@example.com", "password": "StrongPassword123!"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "RATE_LIMITED"
    assert "Retry-After" in blocked.headers

    # Swap to PostgreSQL rate-limiter backend and verify pluggability
    pg_limiter = PostgresRateLimiter()
    set_rate_limiter_backend(pg_limiter)
    for i in range(10):
        res = client.post(
            "/api/v1/auth/register",
            json={"email": f"rl_pg_{i}@example.com", "password": "StrongPassword123!"},
        )
        assert res.status_code == 201

    blocked_pg = client.post(
        "/api/v1/auth/register",
        json={"email": "rl_pg_over@example.com", "password": "StrongPassword123!"},
    )
    assert blocked_pg.status_code == 429


def test_store_settings_public_and_admin_update_with_audit_log(
    client: TestClient, admin_headers, customer_headers
):
    pub = client.get("/api/v1/settings")
    assert pub.status_code == 200
    assert pub.json()["currency_code"] == "INR"
    assert pub.json()["cod_enabled"] is True

    # Customer cannot update admin settings
    denied = client.patch(
        "/api/v1/admin/settings",
        json={"cod_max_open_unpaid_orders": 5},
        headers=customer_headers,
    )
    assert denied.status_code == 403

    # Invalid bounds rejected
    bad = client.patch(
        "/api/v1/admin/settings",
        json={"cod_min_order_minor": 900000, "cod_max_order_minor": 100000},
        headers=admin_headers,
    )
    assert bad.status_code == 400
    assert bad.json()["error"]["code"] == "INVALID_COD_BOUNDS"

    # Admin updates settings
    upd = client.patch(
        "/api/v1/admin/settings",
        json={
            "store_name": "Volt Electronics India",
            "cod_fee_minor": 4900,
            "cod_max_open_unpaid_orders": 3,
            "feature_flags": {"comparison_enabled": True},
        },
        headers=admin_headers,
    )
    assert upd.status_code == 200
    body = upd.json()
    assert body["store_name"] == "Volt Electronics India"
    assert body["cod_fee_minor"] == 4900
    assert body["cod_max_open_unpaid_orders"] == 3

    # Audit log captured the change
    logs = client.get(
        "/api/v1/admin/audit-logs?action=settings.update",
        headers=admin_headers,
    )
    assert logs.status_code == 200
    log_data = logs.json()
    assert log_data["total"] == 1
    entry = log_data["items"][0]
    assert entry["resource_type"] == "store_setting"
    assert entry["before_json"]["cod_fee_minor"] == 0
    assert entry["after_json"]["cod_fee_minor"] == 4900


def test_admin_can_block_and_unblock_customer_cod_with_audit(
    client: TestClient, admin_headers, customer_user, customer_headers
):
    # Customer cannot self-unblock / call admin endpoint
    denied = client.patch(
        f"/api/v1/admin/customers/{customer_user.id}/cod-block",
        json={"cod_blocked": True, "reason": "fake"},
        headers=customer_headers,
    )
    assert denied.status_code == 403

    block = client.patch(
        f"/api/v1/admin/customers/{customer_user.id}/cod-block",
        json={"cod_blocked": True, "reason": "Repeated refused COD deliveries"},
        headers=admin_headers,
    )
    assert block.status_code == 200
    b = block.json()
    assert b["cod_blocked"] is True
    assert b["cod_blocked_reason"] == "Repeated refused COD deliveries"
    assert b["cod_blocked_at"] is not None

    unblock = client.patch(
        f"/api/v1/admin/customers/{customer_user.id}/cod-block",
        json={"cod_blocked": False},
        headers=admin_headers,
    )
    assert unblock.status_code == 200
    assert unblock.json()["cod_blocked"] is False
    assert unblock.json()["cod_blocked_reason"] is None

    logs = client.get(
        "/api/v1/admin/audit-logs?action=customer.cod_block_update",
        headers=admin_headers,
    )
    assert logs.status_code == 200
    assert logs.json()["total"] == 2


def test_idempotency_service_replay_and_conflict(db: Session, customer_user):
    req_hash = idempotency_service.compute_request_hash({"cart_id": 1, "method": "cod"})
    assert (
        idempotency_service.lookup_idempotency(
            db, scope="order_create", key="idem-1", request_hash=req_hash, user_id=customer_user.id
        )
        is None
    )

    idempotency_service.save_idempotency(
        db,
        scope="order_create",
        key="idem-1",
        request_hash=req_hash,
        response_status=201,
        response_body={"order_id": 42},
        user_id=customer_user.id,
    )
    db.commit()

    cached = idempotency_service.lookup_idempotency(
        db, scope="order_create", key="idem-1", request_hash=req_hash, user_id=customer_user.id
    )
    assert cached is not None
    assert cached.status_code == 201
    assert cached.body == {"order_id": 42}

    other_hash = idempotency_service.compute_request_hash({"cart_id": 2, "method": "cod"})
    with pytest.raises(AppError) as exc_info:
        idempotency_service.lookup_idempotency(
            db, scope="order_create", key="idem-1", request_hash=other_hash, user_id=customer_user.id
        )
    assert exc_info.value.status_code == 409
    assert exc_info.value.code == "IDEMPOTENCY_KEY_CONFLICT"


def test_local_storage_and_console_notification_adapters(tmp_path: Path):
    storage = LocalStorageAdapter(base_dir=tmp_path, base_url="/uploads")
    saved = storage.save(
        data=b"fake-image-bytes",
        filename="../phone photo.png",
        content_type="image/png",
        folder="products",
    )
    assert saved.size_bytes == len(b"fake-image-bytes")
    assert saved.url.startswith("/uploads/products/")
    stored_path = tmp_path / saved.storage_key
    assert stored_path.is_file()
    storage.delete(saved.storage_key)
    assert not stored_path.exists()

    email = ConsoleEmailAdapter()
    email.send(EmailMessage(to="a@b.com", subject="Hi", body_text="Hello"))
    assert len(email.sent) == 1

    sms = ConsoleSmsAdapter()
    sms.send(SmsMessage(to="+911234567890", body="Order confirmed"))
    assert len(sms.sent) == 1


def test_baseline_migration_is_idempotent_on_existing_auth_tables(db: Session, make_user):
    """Verify running baseline migration on an already-populated DB preserves existing users."""
    from alembic import command
    from alembic.config import Config as AlembicConfig
    from sqlalchemy import text
    from tests.conftest import BACKEND_DIR, TEST_DATABASE_URL

    existing_user = make_user("preexisting@store.test", roles=["admin"])
    assert existing_user.id is not None

    # Simulate an existing DB created by old create_all (no alembic_version row, only auth tables)
    # by testing that 0001 upgrade succeeds when auth tables already exist.
    from alembic.operations import Operations
    from alembic.runtime.migration import MigrationContext
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "m0001", BACKEND_DIR / "alembic" / "versions" / "0001_baseline_auth_rbac.py"
    )
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    conn = db.connection()
    ctx = MigrationContext.configure(conn)
    with Operations.context(ctx):
        mod.upgrade()

    row = conn.execute(
        text("SELECT email FROM users WHERE id = :id"), {"id": existing_user.id}
    ).scalar_one()
    assert row == "preexisting@store.test"

