# Generic E-Commerce Backend (Electronics Reference Configuration)

A modular, data-driven e-commerce backend built on your existing **FastAPI + SQLAlchemy 2 + PostgreSQL + PyJWT/Argon2 RBAC** template.

The core engine is intentionally **domain-agnostic**: categories, typed filterable/comparable specs, product types (`physical`, `digital`, `service`), add-on services, tax rules, shipping zones, COD limits, and feature flags are all driven by configuration and data—not hardcoded electronics logic.

---

## Architecture Overview

Follows the original layered layout under `backend/app/`:

- `app/core/` — `config.py` (env settings), `permissions.py` (RBAC permissions & roles), `security.py` (Argon2 + JWT), `errors.py` (unified JSON error envelope), `middleware.py` (`X-Request-ID`), `rate_limit.py` (pluggable memory / PostgreSQL rate limiter).
- `app/models/` — SQLAlchemy 2.x models (integer minor-unit `BIGINT` money columns, row-locked inventory, partial unique index preventing double-assigned serials/IMEIs, multi-vendor-ready `vendors` table).
- `app/schemas/` — Pydantic v2 DTOs & `PaginatedResponse[T]`.
- `app/services/` — Module-level functions taking `(db: Session, ...)` that own business logic and transactions.
- `app/adapters/` — Swappable interfaces for `payment` (COD implemented), `shipping`, `notifications` (console/SMTP/webhook), and `storage` (local/S3-ready).
- `app/jobs/` — PostgreSQL transactional outbox / job queue (`FOR UPDATE SKIP LOCKED`) + worker script.
- `app/api/v1/endpoints/` — Thin FastAPI routers mounted at `/api/v1`.
- `alembic/` — Versioned migrations including an idempotent baseline migration (`0001_baseline_auth_rbac`).
- `frontend/src/lib/api.js` — Existing browser cookie-refresh helper.

### Key Rules & Safeguards
- **Money**: Stored strictly as integer minor units (`*_minor`, e.g., INR paise), never floats; all totals calculated server-side.
- **No overselling**: Row locks (`SELECT ... FOR UPDATE`) on `inventory_items`. Checkout holds may expire (`stock_reservations`), while placing a COD order **commits** stock permanently (`on_hand` deducted) so COD orders never expire.
- **Serial/IMEI tracking**: Assigned by warehouse staff during packing (never at checkout). Protected by a PostgreSQL partial unique index (`uq_active_serial_assignment`) so one serial/IMEI can never be active on two orders simultaneously.
- **COD anti-fraud**: Enforces `cod_enabled`, min/max order value, serviceable COD zone, optional COD fee, configurable cap on open unpaid COD orders per customer (`cod_max_open_unpaid_orders`), and per-customer admin COD block (`PATCH /api/v1/admin/customers/{user_id}/cod-block`).
- **Digital goods gate**: Digital products are not released until payment is confirmed (unless `release_digital_before_payment=true`).
- **Idempotency**: `Idempotency-Key` supported on `POST /api/v1/orders/checkout`, `POST /api/v1/admin/payments/{id}/collect-cod`, and `POST /api/v1/admin/payments/{id}/refund`.
- **RBAC & ownership**: Reuses existing JWT/Argon2 auth + RBAC. Public signup (`POST /api/v1/auth/register`) assigns `customer` (no `users:read`). Built-in roles: `admin`, `manager`, `warehouse`, `support`, `customer`, `user`.

---

## Quick Start (Local Development)

Requires Python 3.12+, [uv](https://docs.astral.sh/uv/), and PostgreSQL (or Docker).

```powershell
# 1. Start PostgreSQL via Docker Compose
docker compose up -d db

# 2. Configure environment
Set-Location backend
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Edit backend/.env and set DATABASE_URL and a >=32-char SECRET_KEY

# 3. Install dependencies & run Alembic migrations
uv sync --group dev
uv run alembic upgrade head

# 4. (Optional) Seed realistic Indian electronics catalog in INR (paise) + demo accounts
uv run python -m scripts.seed_electronics --with-demo-users

# 5. Start API server
uv run uvicorn app.main:app --reload
```

OpenAPI interactive docs are served at `http://localhost:8000/docs` and `/redoc`. You can also export the schema to `backend/openapi.json`:

```powershell
uv run python -m scripts.export_openapi
```

### Run the Background Notification & Housekeeping Worker

```powershell
# Continuous loop (dispatches order/payment/shipping/warranty/low-stock notifications + expires stale holds)
uv run python -m scripts.run_worker

# Single pass (suitable for cron / Windows Task Scheduler)
uv run python -m scripts.run_worker --once
```

---

## Quick Start (Full Docker Compose Stack)

Starts PostgreSQL, the FastAPI API (running `alembic upgrade head` automatically), and the background worker:

```powershell
docker compose up --build -d db api worker
```

Seed the running stack:

```powershell
docker compose exec api uv run python -m scripts.seed_electronics --with-demo-users
```

---

## Upgrading an Existing Template Database Without Data Loss

Migration `0001_baseline_auth_rbac` checks whether `users`, `roles`, `permissions`, `user_roles`, `role_permissions`, and `refresh_sessions` already exist before creating them. Existing databases previously initialized with `Base.metadata.create_all` can upgrade directly without losing data:

```powershell
Set-Location backend
uv run alembic upgrade head
```

---

## Running the Test Suite (PostgreSQL)

Integration and unit tests run against an isolated `db_test` PostgreSQL container (`tmpfs`) configured via `TEST_DATABASE_URL`:

```powershell
# Start the test PostgreSQL container (port 5433)
docker compose up -d db_test

# Run all tests
Set-Location backend
uv run pytest -v
```

You can override the target database with:

```powershell
$env:TEST_DATABASE_URL = "postgresql+psycopg://postgres:postgres@localhost:5433/store_test"
uv run pytest -v
```

---

## Demo Accounts (When Seeded with `--with-demo-users`)

| Role | Email | Password |
|---|---|---|
| `admin` (superuser) | `admin@electrostore.in` | `Admin1234!` |
| `warehouse` | `warehouse@electrostore.in` | `Warehouse123!` |
| `support` | `support@electrostore.in` | `Support123!` |
| `customer` | `customer@electrostore.in` | `Customer123!` |

> Change or omit `--with-demo-users` in production.

---

## Adapting This Template to Another Store Type (No Code Changes)

Because the core is generic, repurposing the backend for **fashion/apparel, furniture, books, auto parts, or digital courses** requires only configuration and catalog data:

1. **Store Settings (`PATCH /api/v1/admin/settings`)**:
   - Set `store_name`, `currency_code` (e.g., `USD`, `EUR`, `INR`), `currency_minor_unit`, `tax_inclusive`, `default_tax_rate_bps`, COD bounds/fees, `release_digital_before_payment`, and `feature_flags` (`comparison_enabled`, `reviews_enabled`, `wishlist_enabled`, `guest_cart_enabled`).
2. **Categories & Typed Attributes (`/api/v1/admin/catalog/attributes` & `/categories/{id}/attributes`)**:
   - Define any typed specs (`string`, `integer`, `decimal`, `boolean`, `enum`)—for example, `fabric`, `size`, `fit` for apparel, or `dimensions_cm`, `material`, `assembly_required` for furniture—and bind them per category. Search (`spec=code:op:value`) and within-category comparison work automatically.
3. **Products & Policies (`/api/v1/admin/catalog/products`)**:
   - Choose `product_type`: `physical`, `digital`, or `service`.
   - Toggle `requires_serial` (`false` for apparel/books, `true` for electronics/high-value hardware).
   - Set per-product `warranty_months`, `return_window_days`, and `tax_class_code`.
   - Link optional add-on services (e.g., assembly, gift wrapping, extended protection) or compatible accessories via `/admin/catalog/products/{id}/relations`.
4. **Taxes & Shipping Zones**:
   - Add country/region/postal `tax_rules` and `shipping_zones` + `shipping_rates` via admin endpoints.
5. **Future Multi-Vendor Support**:
   - Every product, inventory item, and order item already carries a `vendor_id` FK (`vendors` table). Enabling multi-vendor later only requires exposing vendor onboarding/payout APIs and toggling `feature_flags.multi_vendor_enabled`.

---

## Adding a New Payment Gateway (e.g., Razorpay or Stripe)

Payments live behind the `PaymentProvider` protocol in [app/adapters/payment/base.py](backend/app/adapters/payment/base.py). To add a gateway alongside COD:

1. **Create an adapter module** such as `backend/app/adapters/payment/razorpay.py` implementing `PaymentProvider`:
   ```python
   from app.adapters.payment.base import (
       PaymentActionResult,
       PaymentEligibilityContext,
       register_payment_provider,
   )

   class RazorpayPaymentProvider:
       name = "razorpay"

       def validate_eligibility(self, ctx: PaymentEligibilityContext) -> int:
           # No extra gateway fee; enforce currency or amount rules if needed
           return 0

       def initiate(self, *, order_number, amount_minor, currency_code, metadata=None):
           # Call Razorpay Orders API using secret from settings / env
           gateway_order_id = "..."
           return PaymentActionResult(
               status="pending",
               provider_reference=gateway_order_id,
               metadata={"gateway_order_id": gateway_order_id},
           )

       def capture(self, *, provider_reference, amount_minor, currency_code, metadata=None):
           # Verify signature / capture payment via gateway SDK
           return PaymentActionResult(status="captured", provider_reference=provider_reference)

       def refund(self, *, provider_reference, amount_minor, currency_code, reason=None):
           # Call gateway refund API and return refund reference
           return PaymentActionResult(status="refunded", provider_reference="rfnd_...")

       def void(self, *, provider_reference, reason=None):
           return PaymentActionResult(status="voided", provider_reference=provider_reference)

   register_payment_provider(RazorpayPaymentProvider())
   ```
2. **Import and register it** in `backend/app/adapters/payment/__init__.py` (guarding on env credentials if optional).
3. **Add secrets to `.env` & `app/core/config.py`** (never hardcode API keys or webhook secrets).
4. **Add a webhook verification endpoint** (e.g., `POST /api/v1/webhooks/razorpay`) that verifies the HMAC signature and marks the `Payment` captured/failed idempotently—reusing `idempotency_service` and unlocking digital goods just like `collect_cod_payment`.
5. Clients then pass `"payment_provider": "razorpay"` to `POST /api/v1/orders/checkout` with zero changes to cart, pricing, inventory, packing, or invoicing.

---

## Swapping Other Adapters

- **Rate Limiter**: Set `RATE_LIMIT_BACKEND=memory` (single process) or `RATE_LIMIT_BACKEND=postgres` (multi-worker), or register a Redis backend via `app.core.rate_limit.set_rate_limiter_backend(...)`.
- **File Storage**: Set `STORAGE_BACKEND=local` (`STORAGE_LOCAL_DIR`, `STORAGE_BASE_URL`) or implement `S3StorageAdapter` (`STORAGE_BACKEND=s3`).
- **Notifications**: Set `EMAIL_BACKEND=console|smtp` and `SMS_BACKEND=console|webhook`, or inject custom adapters via `set_email_adapter` / `set_sms_adapter`.
- **Shipping Carriers**: Register a custom `ShippingProvider` via `app.adapters.shipping.register_shipping_provider(...)` and set matching `carrier_code` on `shipping_rates`.
