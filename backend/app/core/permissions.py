from enum import Enum


class Permission(str, Enum):
    USERS_READ = "users:read"
    USERS_CREATE = "users:create"
    USERS_UPDATE = "users:update"
    USERS_DELETE = "users:delete"

    ROLES_UPDATE = "roles:update"


ROLES: dict[str, list[Permission]] = {
    "admin": list(Permission),
    "manager": [
        Permission.USERS_READ,
        Permission.USERS_CREATE,
        Permission.USERS_UPDATE,
    ],
    "user": [Permission.USERS_READ],
}
