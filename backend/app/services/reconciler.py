from sqlalchemy.orm import Session

from app.repositories import executions as exec_repo

TERMINAL = {"SUCCEEDED", "FAILED", "CANCELLED"}


def reconcile_execution(
    db: Session,
    tenant_id: str,
    execution_id: str,
    temporal_status: str | None,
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
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "NEEDS_ATTENTION",
            error_json={"code": "TEMPORAL_COMPLETED_UNSYNCED"},
        )
    elif temporal_status == "MISSING":
        exec_repo.set_status(
            db,
            tenant_id,
            execution_id,
            "NEEDS_ATTENTION",
            error_json={"code": "TEMPORAL_WORKFLOW_NOT_FOUND"},
        )
    elif temporal_status == "RUNNING" and execution.status == "RECOVERING":
        exec_repo.set_status(db, tenant_id, execution_id, "RUNNING")

    return exec_repo.get_execution(db, tenant_id, execution_id).status
