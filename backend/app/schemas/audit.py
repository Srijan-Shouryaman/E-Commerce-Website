from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict


class AuditLogRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    actor_user_id: int | None
    action: str
    resource_type: str
    resource_id: str
    before_json: dict[str, Any] | None
    after_json: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None
    created_at: datetime
