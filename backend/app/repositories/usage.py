import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import UsageRecord, utcnow


def record(
    db: Session,
    tenant_id: str,
    kind: str,
    quantity: int,
    cost_micros: int = 0,
    execution_id: str | None = None,
    step_id: str | None = None,
    model_or_tool: str | None = None,
) -> UsageRecord:
    row = UsageRecord(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        execution_id=execution_id,
        step_id=step_id,
        kind=kind,
        quantity=quantity,
        cost_micros=cost_micros,
        model_or_tool=model_or_tool,
        created_at=utcnow(),
    )
    db.add(row)
    db.commit()
    db.refresh(row)
    return row


def totals(
    db: Session, tenant_id: str, execution_id: str | None = None
) -> dict[str, int]:
    stmt = select(UsageRecord.kind, func.sum(UsageRecord.quantity), func.sum(UsageRecord.cost_micros)).where(
        UsageRecord.tenant_id == tenant_id
    )
    if execution_id:
        stmt = stmt.where(UsageRecord.execution_id == execution_id)
    stmt = stmt.group_by(UsageRecord.kind)
    result: dict[str, int] = {"token": 0, "tool": 0, "storage": 0, "cost_micros": 0}
    for kind, quantity, cost in db.execute(stmt):
        result[kind] = int(quantity or 0)
        result["cost_micros"] += int(cost or 0)
    return result
