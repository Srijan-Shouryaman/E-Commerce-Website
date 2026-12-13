from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.core.security import hash_password
from app.models.role import Role
from app.models.user import User
from app.schemas.user import UserCreate, UserUpdate
from app.services import auth_service


def list_users(db: Session, page: int = 1, page_size: int = 20) -> tuple[list[User], int]:
    total = int(db.execute(select(func.count(User.id))).scalar_one())
    stmt = (
        select(User)
        .options(selectinload(User.roles))
        .order_by(User.id)
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    return list(db.execute(stmt).scalars()), total


def get_user(db: Session, user_id: int) -> User:
    user = db.execute(
        select(User).where(User.id == user_id).options(selectinload(User.roles))
    ).scalar_one_or_none()
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


def _get_roles(db: Session, names: list[str]) -> list[Role]:
    wanted = set(names)
    if not wanted:
        return []
    found = list(db.execute(select(Role).where(Role.name.in_(wanted))).scalars())
    missing = wanted - {r.name for r in found}
    if missing:
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST,
            f"Unknown roles: {', '.join(sorted(missing))}",
        )
    return found


def _ensure_email_free(db: Session, email: str, exclude_id: int | None = None) -> None:
    stmt = select(User.id).where(User.email == email)
    if exclude_id is not None:
        stmt = stmt.where(User.id != exclude_id)
    if db.execute(stmt).first() is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Email already registered")


def create_user(db: Session, data: UserCreate) -> User:
    email = data.email.strip().lower()
    _ensure_email_free(db, email)

    user = User(
        email=email,
        full_name=data.full_name,
        hashed_password=hash_password(data.password),
        roles=_get_roles(db, data.roles),
    )
    db.add(user)
    db.commit()
    return user


def update_user(db: Session, user_id: int, data: UserUpdate) -> User:
    user = get_user(db, user_id)
    fields = data.model_dump(exclude_unset=True)

    if fields.get("email") is not None:
        email = fields["email"].strip().lower()
        if email != user.email:
            _ensure_email_free(db, email, exclude_id=user_id)
            user.email = email
    if "full_name" in fields:
        user.full_name = fields["full_name"]
    if fields.get("password") is not None:
        user.hashed_password = hash_password(fields["password"])
        auth_service.revoke_all_for_user(db, user.id)  # password change logs out everywhere
    if fields.get("is_active") is not None:
        user.is_active = fields["is_active"]
        if not user.is_active:
            auth_service.revoke_all_for_user(db, user.id)
    if fields.get("roles") is not None:
        user.roles = _get_roles(db, fields["roles"])

    db.commit()
    return user


def delete_user(db: Session, user_id: int) -> None:
    user = get_user(db, user_id)
    db.delete(user)
    db.commit()
