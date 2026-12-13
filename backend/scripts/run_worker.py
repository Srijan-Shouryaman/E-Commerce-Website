"""Background worker for the PostgreSQL notification job queue and periodic housekeeping.

Run continuously:
    uv run python -m scripts.run_worker

Run one pass (cron / CI / tests):
    uv run python -m scripts.run_worker --once
"""

from __future__ import annotations

import argparse
import logging
import time

from app.db.session import SessionLocal
from app.jobs.queue import process_pending_jobs
from app.services import auth_service, idempotency_service, inventory_service

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger("worker")


def run_once(*, batch_size: int = 25) -> dict[str, int]:
    with SessionLocal() as db:
        job_stats = process_pending_jobs(db, batch_size=batch_size)
        expired_res = inventory_service.expire_stale_reservations(db)
        purged_sessions = auth_service.purge_expired_sessions(db)
        purged_idem = idempotency_service.purge_expired_idempotency_keys(db)
    return {
        **job_stats,
        "expired_reservations": expired_res,
        "purged_sessions": purged_sessions,
        "purged_idempotency_keys": purged_idem,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="PostgreSQL job queue & housekeeping worker")
    parser.add_argument("--once", action="store_true", help="Run a single pass and exit")
    parser.add_argument("--poll-seconds", type=float, default=5.0, help="Idle poll interval")
    parser.add_argument("--batch-size", type=int, default=25)
    args = parser.parse_args()

    if args.once:
        stats = run_once(batch_size=args.batch_size)
        logger.info("Worker pass complete: %s", stats)
        return

    logger.info("Starting background worker (poll=%ss, batch=%s)", args.poll_seconds, args.batch_size)
    while True:
        try:
            stats = run_once(batch_size=args.batch_size)
            if stats["processed"] > 0 or stats["expired_reservations"] > 0:
                logger.info("Worker processed: %s", stats)
        except Exception:  # noqa: BLE001
            logger.exception("Worker loop error")
        time.sleep(args.poll_seconds)


if __name__ == "__main__":
    main()
