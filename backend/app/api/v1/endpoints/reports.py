from datetime import datetime

from fastapi import APIRouter, Depends, Query

from app.api.dependencies import DbSession, Pagination, require_permission
from app.core.permissions import Permission
from app.jobs import list_jobs, process_pending_jobs
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.report import JobRead, SalesReportRead
from app.services import report_service

router = APIRouter()


@router.get(
    "/admin/reports/sales",
    response_model=SalesReportRead,
    dependencies=[Depends(require_permission(Permission.REPORTS_READ))],
)
def get_sales_report(
    db: DbSession,
    start_at: datetime | None = Query(default=None),
    end_at: datetime | None = Query(default=None),
    top_n: int = Query(default=10, ge=1, le=50),
):
    return report_service.get_sales_report(
        db, start_at=start_at, end_at=end_at, top_n=top_n
    )


@router.get(
    "/admin/jobs",
    response_model=PaginatedResponse[JobRead],
    dependencies=[Depends(require_permission(Permission.REPORTS_READ))],
)
def list_background_jobs(
    db: DbSession,
    pagination: Pagination,
    job_status: str | None = Query(default=None, alias="status"),
    job_type: str | None = Query(default=None),
):
    items, total = list_jobs(
        db,
        job_status=job_status,
        job_type=job_type,
        page=pagination.page,
        page_size=pagination.page_size,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.post(
    "/admin/jobs/process",
    dependencies=[Depends(require_permission(Permission.SETTINGS_MANAGE))],
)
def process_background_jobs(
    db: DbSession,
    batch_size: int = Query(default=25, ge=1, le=200),
):
    """Trigger one synchronous worker pass to drain due PostgreSQL queue jobs."""
    return process_pending_jobs(db, batch_size=batch_size)
