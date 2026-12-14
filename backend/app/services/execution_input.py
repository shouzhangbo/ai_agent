import hashlib
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Execution, IdempotencyRecord, utcnow
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo


def apply_input(
    db: Session,
    tenant_id: str,
    execution_id: str,
    message_id: str,
    approval_id: str | None = None,
    decision: str | None = None,
    response: dict | None = None,
) -> tuple[Execution, bool]:
    existing = db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.operation == "webhook_input",
            IdempotencyRecord.idempotency_key == message_id,
        )
    )
    if existing is not None:
        return exec_repo.get_execution(db, tenant_id, execution_id), False

    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    if approval_id:
        approval_repo.decide(
            db, tenant_id, approval_id, decision or "reject", response
        )
    exec_repo.set_status(db, tenant_id, execution_id, "RUNNING")

    payload = json.dumps(
        {"decision": decision, "response": response}, sort_keys=True
    )
    db.add(
        IdempotencyRecord(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            execution_id=execution_id,
            operation="webhook_input",
            idempotency_key=message_id,
            request_hash=hashlib.sha256(payload.encode()).hexdigest(),
            status="succeeded",
            created_at=utcnow(),
        )
    )
    db.commit()
    return execution, True
