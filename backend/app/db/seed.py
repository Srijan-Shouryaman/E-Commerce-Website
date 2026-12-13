from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission as PermissionCode, ROLES
from app.models.permission import Permission as PermissionRow
from app.models.role import Role


def seed_rbac(db: Session) -> None:
    """Create permission rows and sync built-in roles from core defaults."""
    permissions_by_name = {
        row.name: row for row in db.execute(select(PermissionRow)).scalars()
    }

    for permission in PermissionCode:
        if permission.value not in permissions_by_name:
            row = PermissionRow(name=permission.value)
            db.add(row)
            permissions_by_name[permission.value] = row

    db.flush()

    role_names = list(ROLES)
    roles_by_name = {
        role.name: role
        for role in db.execute(select(Role).where(Role.name.in_(role_names)))
        .scalars()
    }

    for role_name, permission_codes in ROLES.items():
        role = roles_by_name.get(role_name)
        if role is None:
            role = Role(name=role_name)
            db.add(role)
            roles_by_name[role_name] = role

        # Built-in role grants in core are authoritative and are synced on seed.
        role.permissions = [
            permissions_by_name[permission.value] for permission in permission_codes
        ]

    db.commit()
