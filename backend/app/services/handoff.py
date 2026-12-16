import hashlib
import json
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    Approval,
    Artifact,
    Execution,
    Handoff,
    TaskDependency,
    utcnow,
)
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo
from app.repositories import tasks as tasks_repo
from app.repositories import usage as usage_repo
from app.services import memory


class HandoffError(Exception):
    pass


def package_digest(package: dict) -> str:
    encoded = json.dumps(package, sort_keys=True, default=str)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def verify_package_sha256(package: dict, expected: str | None) -> bool:
    if not expected:
        return True
    normalized = expected.split(":", 1)[-1] if ":" in expected else expected
    return package_digest(package) == normalized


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
    task_by_id = {task.id: task for task in tasks}
    deps_by_task: dict[str, list[str]] = {}
    for dep in db.scalars(
        select(TaskDependency).where(
            TaskDependency.tenant_id == tenant_id,
            TaskDependency.execution_id == execution_id,
        )
    ):
        target = task_by_id.get(dep.task_id)
        source = task_by_id.get(dep.depends_on_task_id)
        if target and source:
            deps_by_task.setdefault(target.task_key, []).append(source.task_key)

    completed = [t.task_key for t in tasks if t.status == "SUCCEEDED"]
    current = next((t.task_key for t in tasks if t.status == "RUNNING"), None)
    evidence = [
        {
            "step": t.task_key,
            "ref": f"task:{t.task_key}",
            "refType": "snapshot",
            "fetchable": True,
        }
        for t in tasks
        if t.status == "SUCCEEDED" and t.result_json
    ]
    plan_tasks = []
    for task in tasks:
        item: dict[str, Any] = {
            "key": task.task_key,
            "title": task.title,
            "dependsOn": deps_by_task.get(task.task_key, []),
        }
        if task.agent_profile_id:
            item["agentProfile"] = task.agent_profile_id
        if task.input_json is not None:
            item["input"] = task.input_json
        if task.retry_policy_json:
            item["retryPolicy"] = task.retry_policy_json
            if isinstance(task.retry_policy_json, dict) and task.retry_policy_json.get(
                "onFailure"
            ):
                item["onFailure"] = task.retry_policy_json["onFailure"]
        plan_tasks.append(item)

    input_json = execution.input_json or {}
    input_data = input_json.get("input") or {}
    acceptance = input_data.get("acceptance") or []
    constraints = input_data.get("constraints") or []
    usage = usage_repo.totals(db, tenant_id, execution_id)
    artifact_rows = list(
        db.scalars(
            select(Artifact).where(
                Artifact.tenant_id == tenant_id,
                Artifact.execution_id == execution_id,
            )
        )
    )
    approval_rows = approval_repo.list_for_execution(
        db, tenant_id, execution_id
    )
    approval_status = {
        "APPROVED": "approved",
        "DENIED": "denied",
        "REJECTED": "denied",
        "EXPIRED": "expired",
    }
    approvals = [
        {"approvalId": row.id, "status": approval_status[row.status]}
        for row in approval_rows
        if row.status in approval_status
    ]
    principal_id = execution.created_by or "assistant"
    memory_refs = [
        f"memory:{item.key}"
        for item in memory.list_active(db, tenant_id, principal_id)
    ]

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
        "constraints": [str(item) for item in constraints][:100],
        "acceptance": [str(item) for item in acceptance][:200],
        "plan": {"version": 1, "tasks": plan_tasks},
        "progress": {
            "completed": completed,
            "current": current,
            "evidence": evidence,
        },
        "context": {
            "systemPromptRef": execution.agent_profile_id,
            "taskStateRef": f"exec:{execution.id}",
            "historySummaryRef": None,
            "tokenUsage": {
                "used": int(usage.get("token", 0)),
                "left": 0,
            },
        },
        "memoryRefs": memory_refs,
        "artifactRefs": [row.object_key for row in artifact_rows],
        "approvals": approvals,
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
    if execution.status in {"SUCCEEDED", "FAILED", "CANCELLED"}:
        raise HandoffError("execution already finished")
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


def _get_handoff(db: Session, tenant_id: str, handoff_id: str) -> Handoff:
    handoff = db.scalar(
        select(Handoff).where(
            Handoff.tenant_id == tenant_id, Handoff.id == handoff_id
        )
    )
    if handoff is None:
        raise HandoffError("handoff not found")
    return handoff


def complete_handoff(
    db: Session, tenant_id: str, handoff_id: str, accepted: bool
) -> Handoff:
    handoff = _get_handoff(db, tenant_id, handoff_id)
    if handoff.status != "requested":
        raise HandoffError(f"handoff already {handoff.status}")
    execution = exec_repo.get_execution(db, tenant_id, handoff.execution_id)
    if int(execution.host_epoch or 1) != int(handoff.from_epoch):
        handoff.status = "rejected"
        handoff.error_json = {"code": "STALE_EPOCH"}
        db.commit()
        raise HandoffError("stale handoff epoch")
    if accepted:
        expected_sha = handoff.package_sha256
        if expected_sha and handoff.package_json is not None:
            if package_digest(handoff.package_json) != expected_sha:
                handoff.status = "rejected"
                handoff.error_json = {"code": "PACKAGE_HASH_MISMATCH"}
                db.commit()
                raise HandoffError("package hash mismatch")
        handoff.status = "accepted"
        execution.host_type = handoff.to_host
        execution.host_device_id = handoff.to_device_id
        execution.host_epoch = handoff.to_epoch
        execution.status = "RUNNING"
        execution.suspended_at = None
    else:
        handoff.status = "rejected"
        execution.status = "RUNNING"
        execution.suspended_at = None
    db.commit()
    db.refresh(handoff)
    return handoff


def rollback_handoff(
    db: Session, tenant_id: str, handoff_id: str
) -> Handoff:
    handoff = _get_handoff(db, tenant_id, handoff_id)
    if handoff.status != "accepted":
        raise HandoffError("only accepted handoff can be rolled back")
    execution = exec_repo.get_execution(db, tenant_id, handoff.execution_id)
    if int(execution.host_epoch or 1) != int(handoff.to_epoch):
        raise HandoffError("execution moved past handoff epoch")
    handoff.status = "rolled_back"
    handoff.error_json = {"code": "ROLLED_BACK"}
    execution.host_type = handoff.from_host
    execution.host_device_id = handoff.from_device_id
    execution.host_epoch = int(handoff.to_epoch) + 1
    execution.status = "RUNNING"
    execution.suspended_at = None
    db.commit()
    db.refresh(handoff)
    return handoff


def import_task_package(
    db: Session,
    tenant_id: str,
    package: dict,
    expected_sha256: str | None = None,
) -> Execution:
    execution_id = package.get("executionId")
    if not execution_id:
        raise HandoffError("package missing executionId")
    if int(package.get("schemaVersion") or 1) != 1:
        raise HandoffError("unsupported schema version")
    if not verify_package_sha256(package, expected_sha256):
        raise HandoffError("package hash mismatch")
    execution = db.get(Execution, execution_id)
    if execution is None:
        raise HandoffError("execution not found")
    if execution.tenant_id != tenant_id:
        raise HandoffError("tenant mismatch")
    target_epoch = int(package.get("epoch") or execution.host_epoch or 1) + 1
    if execution.host_type == "cloud" and int(execution.host_epoch or 1) == target_epoch:
        return execution
    if int(execution.host_epoch or 1) > target_epoch:
        raise HandoffError("stale package epoch")

    plan = package.get("plan")
    if isinstance(plan, dict) and plan.get("tasks"):
        tasks_repo.create_plan(db, tenant_id, execution_id, plan)
    progress = package.get("progress") or {}
    for key in progress.get("completed") or []:
        tasks_repo.set_status(
            db,
            tenant_id,
            execution_id,
            str(key),
            "SUCCEEDED",
            {"task": key, "restoredFrom": "taskPackage"},
        )
    current = progress.get("current")
    if current:
        tasks_repo.set_status(
            db, tenant_id, execution_id, str(current), "PENDING"
        )

    execution.host_type = "cloud"
    execution.host_device_id = None
    execution.host_epoch = target_epoch
    execution.status = "RUNNING"
    execution.suspended_at = None
    db.commit()
    db.refresh(execution)
    return execution
