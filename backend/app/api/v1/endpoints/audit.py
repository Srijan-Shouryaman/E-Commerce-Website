from fastapi import APIRouter, Depends, Query

from app.api.dependencies import DbSession, Pagination, require_permission
from app.core.permissions import Permission
from app.schemas.audit import AuditLogRead
from app.schemas.common import PaginatedResponse, paginate
from app.services import audit_service

router = APIRouter()


@router.get(
    "",
    response_model=PaginatedResponse[AuditLogRead],
    dependencies=[Depends(require_permission(Permission.AUDIT_READ))],
)
def list_audit_logs(
    db: DbSession,
    pagination: Pagination,
    action: str | None = Query(default=None),
    resource_type: str | None = Query(default=None),
    resource_id: str | None = Query(default=None),
    actor_user_id: int | None = Query(default=None),
):
    items, total = audit_service.list_audit_logs(
        db,
        page=pagination.page,
        page_size=pagination.page_size,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        actor_user_id=actor_user_id,
    )
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)
