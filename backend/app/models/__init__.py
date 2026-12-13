# Import every model so SQLAlchemy registers them on Base.metadata.
from app.models.permission import Permission
from app.models.refresh_session import RefreshSession
from app.models.role import Role
from app.models.user import User

__all__ = ["Permission", "RefreshSession", "Role", "User"]