import hashlib
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Execution, IdempotencyRecord, utcnow
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo

TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}


class InputError(Exception):
    pass


class InputConflict(InputError):
    pass


class ApprovalNotFound(InputError):
    pass


class ApprovalMismatch(InputError):
    pass


class ExecutionFinished(InputError):
    pass


def input_request_hash(decision: str | None, response: dict | None) -> str:
    payload = json.dumps(
        {"decision": decision, "response": response}, sort_keys=True
    )
    return hashlib.sha256(payload.encode()).hexdigest()


def apply_input(
    db: Session,
    tenant_id: str,
    execution_id: str,
    message_id: str | None,
    approval_id: str | None = None,
    decision: str | None = None,
    response: dict | None = None,
    *,
    check_hash: bool = False,
) -> tuple[Execution, bool]:
    if message_id:
        existing = find_input(db, tenant_id, message_id)
        if existing is not None:
            if check_hash and existing.request_hash != input_request_hash(
                decision, response
            ):
                raise InputConflict("message_id reused with different input")
            return exec_repo.get_execution(db, tenant_id, execution_id), False

    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    if execution.status in TERMINAL or execution.status == "CANCELLING":
        raise ExecutionFinished(f"execution is {execution.status}")
    if approval_id:
        approval = approval_repo.get_approval(db, tenant_id, approval_id)
        if approval is None:
            raise ApprovalNotFound("approval not found")
        if approval.execution_id != execution_id:
            raise ApprovalMismatch("approval does not belong to execution")
        approval_repo.decide(
            db, tenant_id, approval_id, decision or "reject", response, commit=False
        )
    execution.status = "RUNNING"
    execution.updated_at = utcnow()
    if message_id:
        db.add(
            IdempotencyRecord(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                execution_id=execution_id,
                operation="execution_input",
                idempotency_key=message_id,
                request_hash=input_request_hash(decision, response),
                status="succeeded",
                created_at=utcnow(),
            )
        )
    db.commit()
    return execution, True


def find_input(
    db: Session, tenant_id: str, message_id: str
) -> IdempotencyRecord | None:
    return db.scalar(
        select(IdempotencyRecord).where(
            IdempotencyRecord.tenant_id == tenant_id,
            IdempotencyRecord.operation.in_(("execution_input", "webhook_input")),
            IdempotencyRecord.idempotency_key == message_id,
        )
    )


def record_input(
    db: Session,
    tenant_id: str,
    execution_id: str,
    message_id: str,
    decision: str | None = None,
    response: dict | None = None,
) -> None:
    db.add(
        IdempotencyRecord(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            execution_id=execution_id,
            operation="execution_input",
            idempotency_key=message_id,
            request_hash=input_request_hash(decision, response),
            status="succeeded",
            created_at=utcnow(),
        )
    )
    db.commit()
