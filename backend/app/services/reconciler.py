from typing import Any

from sqlalchemy.orm import Session

from app.repositories import executions as exec_repo
from app.repositories import tasks as tasks_repo

TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}
UNSETTLED = (
    "RUNNING",
    "RECOVERING",
    "PAUSING",
    "PAUSED",
    "CANCELLING",
    "NEEDS_ATTENTION",
)


def _apply_workflow_result(
    db: Session,
    tenant_id: str,
    execution_id: str,
    workflow_result: Any,
) -> str:
    if not isinstance(workflow_result, dict):
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "NEEDS_ATTENTION",
            error_json={"code": "TEMPORAL_COMPLETED_UNSYNCED"},
        )
        return "NEEDS_ATTENTION"

    result_status = workflow_result.get("status")
    if result_status == "CANCELLED":
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "CANCELLED",
            error_json={"code": "CANCELLED"},
        )
    elif result_status in {"FAILED", "NEEDS_ATTENTION"}:
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            result_status,
            error_json=workflow_result.get("error")
            or {"code": "TEMPORAL_WORKFLOW_ABORTED"},
        )
    else:
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "SUCCEEDED",
            result_json=workflow_result,
        )
    _reconcile_tasks(db, tenant_id, execution_id, workflow_result)
    return exec_repo.get_execution(db, tenant_id, execution_id).status


def _reconcile_tasks(
    db: Session,
    tenant_id: str,
    execution_id: str,
    workflow_result: dict,
) -> None:
    tasks = workflow_result.get("tasks")
    if not isinstance(tasks, dict):
        return
    for key, value in tasks.items():
        if not isinstance(value, dict):
            status = "SUCCEEDED"
            result = {"task": key, "result": value}
        elif value.get("error"):
            status = "FAILED"
            result = value
        else:
            status = "SUCCEEDED"
            result = value
        tasks_repo.set_status(
            db, tenant_id, execution_id, key, status, result
        )


def reconcile_execution(
    db: Session,
    tenant_id: str,
    execution_id: str,
    temporal_status: str | None,
    workflow_state: dict | None = None,
    workflow_result: Any = None,
) -> str:
    execution = exec_repo.get_execution(db, tenant_id, execution_id)
    if execution.status in TERMINAL:
        return execution.status

    if temporal_status in {"CANCELED", "CANCELLED", "TERMINATED"}:
        exec_repo.set_status(db, tenant_id, execution_id, "CANCELLED")
    elif temporal_status == "FAILED":
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "FAILED",
            error_json={"code": "TEMPORAL_FAILED"},
        )
    elif temporal_status == "COMPLETED":
        return _apply_workflow_result(
            db, tenant_id, execution_id, workflow_result
        )
    elif temporal_status == "MISSING":
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "NEEDS_ATTENTION",
            error_json={"code": "TEMPORAL_WORKFLOW_NOT_FOUND"},
        )
    elif temporal_status in {None, "RUNNING"}:
        current = execution.status
        if current == "RECOVERING":
            exec_repo.set_status(db, tenant_id, execution_id, "RUNNING")
        if isinstance(workflow_state, dict):
            paused = bool(workflow_state.get("paused"))
            if current == "PAUSING" and paused:
                exec_repo.set_status(db, tenant_id, execution_id, "PAUSED")
            elif current == "PAUSED" and not paused:
                exec_repo.set_status(db, tenant_id, execution_id, "RUNNING")

    return exec_repo.get_execution(db, tenant_id, execution_id).status
