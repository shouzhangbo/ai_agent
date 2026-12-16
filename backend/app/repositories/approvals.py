import uuid
from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Approval, utcnow

APPROVAL_TTL = timedelta(days=7)


class NotFound(Exception):
    pass


def create_approval(
    db: Session,
    tenant_id: str,
    execution_id: str,
    step_id: str | None,
    question: str | None,
    input_schema: dict | None,
    expires_at=None,
) -> Approval:
    approval = Approval(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        execution_id=execution_id,
        step_id=step_id,
        status="WAITING",
        question=question,
        input_schema=input_schema,
        expires_at=expires_at or (utcnow() + APPROVAL_TTL),
        created_at=utcnow(),
    )
    db.add(approval)
    db.commit()
    db.refresh(approval)
    return approval


def get_approval(db: Session, tenant_id: str, approval_id: str) -> Approval | None:
    return db.scalar(
        select(Approval).where(
            Approval.tenant_id == tenant_id, Approval.id == approval_id
        )
    )


def list_for_execution(
    db: Session, tenant_id: str, execution_id: str, limit: int = 100
) -> list[Approval]:
    return list(
        db.scalars(
            select(Approval)
            .where(
                Approval.tenant_id == tenant_id,
                Approval.execution_id == execution_id,
            )
            .order_by(Approval.created_at.desc())
            .limit(limit)
        )
    )


def decide(
    db: Session,
    tenant_id: str,
    approval_id: str,
    decision: str,
    response: dict | None = None,
    *,
    commit: bool = True,
) -> Approval:
    approval = get_approval(db, tenant_id, approval_id)
    if approval is None:
        raise NotFound("approval not found")
    if approval.status != "WAITING":
        return approval  # idempotent: only the first decision wins
    if approval.expires_at is not None and approval.expires_at <= utcnow():
        approval.status = "EXPIRED"
        approval.consumed_at = utcnow()
        if commit:
            db.commit()
        return approval
    status = (
        "APPROVED"
        if str(decision).lower() in {"approve", "approved", "yes"}
        else "REJECTED"
    )
    approval.status = status
    approval.response_json = response
    approval.consumed_at = utcnow()
    if commit:
        db.commit()
    return approval
