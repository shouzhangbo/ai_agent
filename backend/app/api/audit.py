from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.services import audit

router = APIRouter(prefix="/v1/audit")


@router.get("")
def list_audit(
    limit: int = Query(default=100, ge=1, le=500),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    rows = audit.list_logs(db, principal.tenant_id, limit)
    return [
        {
            "id": row.id,
            "principal_id": row.principal_id,
            "action": row.action,
            "resource_type": row.resource_type,
            "resource_id": row.resource_id,
            "detail": row.detail_json,
            "created_at": row.created_at.isoformat(),
        }
        for row in rows
    ]
