from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.dependencies import DbSession, Pagination, has_permissions, require_permission
from app.core.permissions import Permission
from app.models.user import User
from app.schemas.common import PaginatedResponse, paginate
from app.schemas.user import UserCreate, UserRead, UserUpdate
from app.services import user_service

router = APIRouter()


def _check_can_assign_roles(caller: User) -> None:
    """Assigning roles is privileged: it needs roles:update on top of users:*."""
    if not has_permissions(caller, Permission.ROLES_UPDATE):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "Not enough permissions to assign roles"
        )


@router.get(
    "",
    response_model=PaginatedResponse[UserRead],
    dependencies=[Depends(require_permission(Permission.USERS_READ))],
)
def list_users(db: DbSession, pagination: Pagination):
    items, total = user_service.list_users(db, pagination.page, pagination.page_size)
    return paginate(items, total=total, page=pagination.page, page_size=pagination.page_size)


@router.get(
    "/{user_id}",
    response_model=UserRead,
    dependencies=[Depends(require_permission(Permission.USERS_READ))],
)
def get_user(user_id: int, db: DbSession):
    return user_service.get_user(db, user_id)


@router.post("", response_model=UserRead, status_code=status.HTTP_201_CREATED)
def create_user(
    body: UserCreate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.USERS_CREATE))],
):
    if body.roles:
        _check_can_assign_roles(caller)
    return user_service.create_user(db, body)


@router.patch("/{user_id}", response_model=UserRead)
def update_user(
    user_id: int,
    body: UserUpdate,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.USERS_UPDATE))],
):
    if body.roles is not None:
        _check_can_assign_roles(caller)
    return user_service.update_user(db, user_id, body)


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    db: DbSession,
    caller: Annotated[User, Depends(require_permission(Permission.USERS_DELETE))],
) -> None:
    if caller.id == user_id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You cannot delete yourself")
    user_service.delete_user(db, user_id)
