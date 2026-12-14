import hashlib
import json
import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Execution, Handoff, utcnow
from app.repositories import executions as exec_repo
from app.repositories import tasks as tasks_repo


class HandoffError(Exception):
    pass


def is_current_epoch(
    db: Session, tenant_id: str, execution_id: str, epoch: int
) -> bool:
    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    return int(execution.host_epoch or 1) == int(epoch)


def build_task_package(
    db: Session, tenant_id: str, execution_id: str
) -> dict:
    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    tasks = tasks_repo.list_tasks(db, tenant_id, execution_id)
    completed = [t.task_key for t in tasks if t.status == "SUCCEEDED"]
    current = next((t.task_key for t in tasks if t.status == "RUNNING"), None)
    plan = {
        "version": 1,
        "tasks": [
            {"key": t.task_key, "title": t.title, "dependsOn": []} for t in tasks
        ],
    }
    return {
        "schemaVersion": 1,
        "executionId": execution.id,
        "traceId": None,
        "epoch": int(execution.host_epoch or 1),
        "createdAt": utcnow().isoformat() + "Z",
        "producer": {
            "hostType": execution.host_type or "cloud",
            "deviceId": execution.host_device_id,
            "connectorVersion": "0.1.0",
        },
        "goal": execution.prompt,
        "constraints": [],
        "acceptance": [],
        "plan": plan,
        "progress": {"completed": completed, "current": current, "evidence": []},
        "context": {
            "systemPromptRef": None,
            "taskStateRef": f"exec:{execution.id}",
            "historySummaryRef": None,
            "tokenUsage": {"used": 0, "left": 0},
        },
        "memoryRefs": [],
        "artifactRefs": [],
        "approvals": [],
    }


def start_handoff(
    db: Session,
    tenant_id: str,
    execution_id: str,
    to_host: str,
    to_device_id: str | None = None,
    package: dict | None = None,
) -> Handoff:
    if to_host not in {"cloud", "local"}:
        raise HandoffError("invalid to_host")
    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    from_host = execution.host_type or "cloud"
    if from_host == to_host:
        raise HandoffError("already on target host")
    if to_host == "local" and not to_device_id:
        raise HandoffError("device_id required for local host")

    pkg = package or build_task_package(db, tenant_id, execution_id)
    encoded = json.dumps(pkg, sort_keys=True, default=str)
    from_epoch = int(execution.host_epoch or 1)
    handoff = Handoff(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        execution_id=execution_id,
        from_host=from_host,
        to_host=to_host,
        from_device_id=execution.host_device_id,
        to_device_id=to_device_id,
        from_epoch=from_epoch,
        to_epoch=from_epoch + 1,
        package_ref=f"inline:{uuid.uuid4().hex}",
        package_sha256=hashlib.sha256(encoded.encode("utf-8")).hexdigest(),
        package_json=pkg,
        status="requested",
        created_at=utcnow(),
    )
    db.add(handoff)
    execution.status = "PAUSING"
    db.commit()
    db.refresh(handoff)
    return handoff


def complete_handoff(
    db: Session, tenant_id: str, handoff_id: str, accepted: bool
) -> Handoff:
    handoff = db.scalar(
        select(Handoff).where(
            Handoff.tenant_id == tenant_id, Handoff.id == handoff_id
        )
    )
    if handoff is None:
        raise HandoffError("handoff not found")
    execution = exec_repo.get_execution(db, tenant_id, handoff.execution_id)
    if accepted:
        handoff.status = "accepted"
        execution.host_type = handoff.to_host
        execution.host_device_id = handoff.to_device_id
        execution.host_epoch = handoff.to_epoch
        execution.status = "RUNNING"
        execution.suspended_at = None
    else:
        handoff.status = "rejected"
        execution.status = "RUNNING"
    db.commit()
    db.refresh(handoff)
    return handoff


def import_task_package(
    db: Session, tenant_id: str, package: dict
) -> Execution:
    execution_id = package.get("executionId")
    if not execution_id:
        raise HandoffError("package missing executionId")
    execution = db.get(Execution, execution_id)
    if execution is None:
        raise HandoffError("execution not found")
    if execution.tenant_id != tenant_id:
        raise HandoffError("tenant mismatch")
    execution.host_type = "cloud"
    execution.host_device_id = None
    execution.host_epoch = int(package.get("epoch") or execution.host_epoch or 1) + 1
    execution.status = "RUNNING"
    db.commit()
    db.refresh(execution)
    return execution
