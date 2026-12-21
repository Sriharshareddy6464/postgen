"""Reusable compliance and security audit logging helper."""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from backend.app.models.entities import AuditLog


def record_audit_log(
    db: Session,
    *,
    action: str,
    resource_type: str,
    resource_id: str | uuid.UUID,
    actor_user_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
    metadata: dict[str, Any] | None = None,
) -> AuditLog:
    """Append an immutable audit log record to the current DB transaction."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        client_id=client_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        metadata_json=metadata or {},
    )
    db.add(entry)
    return entry
