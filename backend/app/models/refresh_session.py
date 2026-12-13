from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RefreshSession(Base):
    """One row per login session (token family). Deleting the row ends the session."""

    __tablename__ = "refresh_sessions"

    # Also the `sid` claim inside every refresh token of this session
    family_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )

    current_jti: Mapped[str] = mapped_column(String(32))
    # The token that was current before the last rotation (accepted during the grace window)
    previous_jti: Mapped[str | None] = mapped_column(String(32))
    # When current_jti was issued (its `iat`); the grace window is measured from here
    rotated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Expiry of current_jti, which is also the session's expiry
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )