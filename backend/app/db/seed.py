from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.permissions import Permission as PermissionCode, ROLES
from app.models.permission import Permission as PermissionRow
from app.models.role import Role
from app.models.store_setting import DEFAULT_FEATURE_FLAGS, StoreSetting
from app.models.vendor import Vendor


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


def seed_platform_defaults(db: Session) -> None:
    """Ensure default single vendor and store settings row exist."""
    vendor = db.execute(
        select(Vendor).where(Vendor.is_default.is_(True))
    ).scalar_one_or_none()
    if vendor is None:
        db.add(
            Vendor(
                name="Default Store Vendor",
                slug="default",
                is_default=True,
                is_active=True,
            )
        )

    store_setting = db.execute(
        select(StoreSetting).where(StoreSetting.store_key == "default")
    ).scalar_one_or_none()
    if store_setting is None:
        db.add(
            StoreSetting(
                store_key="default",
                feature_flags=dict(DEFAULT_FEATURE_FLAGS),
            )
        )

    db.commit()
