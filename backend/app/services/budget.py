from sqlalchemy.orm import Session

from app.models import Tenant
from app.repositories import usage as usage_repo


class BudgetExceeded(Exception):
    pass


def limits_for(db: Session, tenant_id: str) -> dict:
    tenant = db.get(Tenant, tenant_id)
    if tenant is None or not tenant.limits_json:
        return {}
    return tenant.limits_json


def check_budget(
    db: Session,
    tenant_id: str,
    kind: str,
    delta: int,
    execution_id: str | None = None,
) -> None:
    limits = limits_for(db, tenant_id)
    max_key = {"token": "max_tokens", "tool": "max_tool_calls"}.get(kind)
    if max_key is None or max_key not in limits:
        return
    used = usage_repo.totals(db, tenant_id, execution_id).get(kind, 0)
    if used + max(delta, 0) > int(limits[max_key]):
        raise BudgetExceeded(f"{kind} budget exceeded: {used}+{delta}>{limits[max_key]}")
