from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.repositories import usage as usage_repo

router = APIRouter(prefix="/v1/usage")


@router.get("")
def get_usage(
    execution_id: str | None = Query(default=None),
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    return usage_repo.totals(db, principal.tenant_id, execution_id)
