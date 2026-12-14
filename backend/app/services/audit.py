import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AuditLog, utcnow


def record(
    db: Session,
    tenant_id: str,
    principal_id: str | None,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    detail: dict[str, Any] | None = None,
) -> AuditLog:
    row = AuditLog(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        principal_id=principal_id,
        action=action,
        resource_type=resource_type,
        resource_id=resource_id,
        detail_json=detail,
        created_at=utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def list_logs(db: Session, tenant_id: str, limit: int = 100) -> list[AuditLog]:
    return list(
        db.scalars(
            select(AuditLog)
            .where(AuditLog.tenant_id == tenant_id)
            .order_by(AuditLog.created_at.desc())
            .limit(limit)
        )
    )
