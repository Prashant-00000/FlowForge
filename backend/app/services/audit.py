from uuid import UUID

from fastapi import Request
from sqlalchemy.orm import Session

from app.models.audit import AuditLog


def record_audit(
    db: Session,
    request: Request,
    action: str,
    resource_type: str,
    *,
    actor_user_id: UUID | None = None,
    workspace_id: UUID | None = None,
    resource_id: UUID | None = None,
    metadata: dict[str, object] | None = None,
) -> None:
    db.add(
        AuditLog(
            actor_user_id=actor_user_id,
            workspace_id=workspace_id,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            request_id=request.headers.get("x-request-id", "")[:100] or None,
            metadata_json=metadata or {},
        )
    )
