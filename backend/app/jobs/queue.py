from __future__ import annotations

from datetime import datetime, timedelta, timezone
import logging
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.adapters.notifications import (
    EmailMessage,
    SmsMessage,
    get_email_adapter,
    get_sms_adapter,
)
from app.models.customer_profile import CustomerProfile
from app.models.inventory import InventoryItem
from app.models.job import Job
from app.models.user import User
from app.services import inventory_service, order_service, settings_service

logger = logging.getLogger(__name__)


def enqueue_job(
    db: Session,
    *,
    job_type: str,
    payload: dict[str, Any],
    run_at: datetime | None = None,
    max_attempts: int = 5,
) -> Job:
    """Insert a job into the PostgreSQL queue inside the caller's transaction."""
    job = Job(
        job_type=job_type,
        payload_json=payload,
        status="pending",
        run_at=run_at or datetime.now(timezone.utc),
        max_attempts=max_attempts,
    )
    db.add(job)
    return job


def _on_domain_event(db: Session, event_type: str, payload: dict[str, Any]) -> None:
    enqueue_job(db, job_type=f"notify:{event_type}", payload=payload)


def _on_low_stock(db: Session, item: InventoryItem) -> None:
    enqueue_job(
        db,
        job_type="notify:inventory.low_stock",
        payload={
            "variant_id": item.variant_id,
            "on_hand": item.on_hand,
            "reserved": item.reserved,
            "available": item.on_hand - item.reserved,
            "threshold": item.low_stock_threshold,
        },
    )


def register_event_hooks() -> None:
    """Connect domain event producers (orders, payments, shipping, warranty, inventory) to the PG job queue."""
    order_service.set_event_emitter(_on_domain_event)
    inventory_service.set_low_stock_callback(_on_low_stock)


def _format_notification(
    store_name: str, event_type: str, payload: dict[str, Any]
) -> tuple[str, str]:
    order_num = payload.get("order_number", "")
    templates: dict[str, tuple[str, str]] = {
        "order.created": (
            f"[{store_name}] Order {order_num} confirmed",
            f"Your order {order_num} has been placed (total minor units: {payload.get('total_minor')}).",
        ),
        "order.packed": (
            f"[{store_name}] Order {order_num} packed",
            f"Your order {order_num} has been packed and is ready for dispatch.",
        ),
        "order.cancelled": (
            f"[{store_name}] Order {order_num} cancelled",
            f"Your order {order_num} has been cancelled.",
        ),
        "payment.collected": (
            f"[{store_name}] Payment received for {order_num}",
            f"We received your COD payment for order {order_num}.",
        ),
        "payment.refunded": (
            f"[{store_name}] Refund processed for {order_num}",
            f"A refund of {payload.get('amount_minor')} minor units was recorded for order {order_num}.",
        ),
        "shipping.shipped": (
            f"[{store_name}] Order {order_num} shipped",
            f"Your order {order_num} shipped via {payload.get('carrier_code')} (tracking: {payload.get('tracking_number')}).",
        ),
        "shipping.delivered": (
            f"[{store_name}] Order {order_num} delivered",
            f"Your order {order_num} was delivered. Any applicable product warranties are now active.",
        ),
        "shipping.refused": (
            f"[{store_name}] Delivery refused for {order_num}",
            f"Delivery for order {order_num} was marked refused ({payload.get('reason', '')}).",
        ),
        "warranty.activated": (
            f"[{store_name}] Warranty activated for {order_num}",
            f"{payload.get('warranty_count', 1)} warranty record(s) activated for order {order_num}.",
        ),
        "warranty.claim_submitted": (
            f"[{store_name}] Warranty claim {payload.get('claim_number', '')} submitted",
            f"We received your warranty claim {payload.get('claim_number', '')}.",
        ),
        "warranty.claim_updated": (
            f"[{store_name}] Warranty claim {payload.get('claim_number', '')} updated",
            f"Your warranty claim {payload.get('claim_number', '')} status is now '{payload.get('status')}'.",
        ),
        "return.requested": (
            f"[{store_name}] Return {payload.get('return_number', '')} requested",
            f"Your return request {payload.get('return_number', '')} has been received.",
        ),
        "return.completed": (
            f"[{store_name}] Return {payload.get('return_number', '')} completed",
            f"Your return request {payload.get('return_number', '')} has been completed.",
        ),
        "inventory.low_stock": (
            f"[{store_name}] Low stock alert (variant #{payload.get('variant_id')})",
            f"Variant #{payload.get('variant_id')} available stock is {payload.get('available')} (threshold: {payload.get('threshold')}).",
        ),
    }
    return templates.get(
        event_type,
        (f"[{store_name}] Event {event_type}", f"Notification event: {event_type} ({payload})"),
    )


def _execute_job(db: Session, job: Job) -> None:
    if not job.job_type.startswith("notify:"):
        logger.info("Ignoring unknown job_type=%s", job.job_type)
        return

    event_type = job.job_type.removeprefix("notify:")
    payload = job.payload_json or {}
    store = settings_service.get_store_settings(db)
    subject, body = _format_notification(store.store_name, event_type, payload)

    email_adapter = get_email_adapter()
    sms_adapter = get_sms_adapter()

    user_id = payload.get("user_id")
    if user_id is not None:
        user = db.get(User, int(user_id))
        if user is not None:
            email_adapter.send(EmailMessage(to=user.email, subject=subject, body_text=body))
            profile = db.get(CustomerProfile, user.id)
            if profile and profile.phone:
                sms_adapter.send(SmsMessage(to=profile.phone, body=body))
    else:
        # Operational alert (e.g., low stock)
        email_adapter.send(
            EmailMessage(to="ops@store.local", subject=subject, body_text=body)
        )


def process_pending_jobs(db: Session, *, batch_size: int = 20) -> dict[str, int]:
    """Claim and process due pending jobs using PostgreSQL FOR UPDATE SKIP LOCKED."""
    now = datetime.now(timezone.utc)
    jobs = list(
        db.execute(
            select(Job)
            .where(Job.status == "pending", Job.run_at <= now)
            .order_by(Job.run_at.asc(), Job.id.asc())
            .limit(batch_size)
            .with_for_update(skip_locked=True)
        ).scalars()
    )

    processed = 0
    succeeded = 0
    failed = 0

    for job in jobs:
        job.status = "processing"
        job.locked_at = now
        job.attempts += 1
        db.flush()

        processed += 1
        try:
            _execute_job(db, job)
            job.status = "completed"
            job.completed_at = datetime.now(timezone.utc)
            job.last_error = None
            succeeded += 1
        except Exception as exc:  # noqa: BLE001
            job.last_error = str(exc)
            if job.attempts >= job.max_attempts:
                job.status = "failed"
            else:
                backoff_sec = min(3600, 15 * (2 ** (job.attempts - 1)))
                job.status = "pending"
                job.run_at = datetime.now(timezone.utc) + timedelta(seconds=backoff_sec)
            failed += 1

    db.commit()
    return {"processed": processed, "succeeded": succeeded, "failed": failed}


def list_jobs(
    db: Session,
    *,
    job_status: str | None = None,
    job_type: str | None = None,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[Job], int]:
    filters = []
    if job_status:
        filters.append(Job.status == job_status)
    if job_type:
        filters.append(Job.job_type == job_type)
    total = int(db.execute(select(func.count(Job.id)).where(*filters)).scalar_one())
    rows = list(
        db.execute(
            select(Job)
            .where(*filters)
            .order_by(Job.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        ).scalars()
    )
    return rows, total
