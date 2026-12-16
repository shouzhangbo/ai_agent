import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Task, TaskDependency, utcnow


def create_plan(
    db: Session, tenant_id: str, execution_id: str, plan: dict[str, Any]
) -> None:
    items = plan.get("tasks") or []
    existing = {
        row.task_key: row
        for row in db.scalars(
            select(Task).where(
                Task.tenant_id == tenant_id, Task.execution_id == execution_id
            )
        )
    }
    by_key: dict[str, Task] = dict(existing)
    for item in items:
        key = item.get("key")
        if not key:
            continue
        task = by_key.get(key)
        if task is None:
            task = Task(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                execution_id=execution_id,
                task_key=key,
                title=item.get("title"),
                agent_profile_id=item.get("agentProfile"),
                status="PENDING",
                input_json=item.get("input"),
                retry_policy_json=(
                    item.get("retryPolicy")
                    or ({"onFailure": item.get("onFailure")} if item.get("onFailure") else None)
                ),
                created_at=utcnow(),
            )
            db.add(task)
            by_key[key] = task
    db.flush()

    for item in items:
        key = item.get("key")
        if not key or key not in by_key:
            continue
        for dep in item.get("dependsOn") or []:
            if dep not in by_key:
                continue
            exists = db.scalar(
                select(TaskDependency).where(
                    TaskDependency.task_id == by_key[key].id,
                    TaskDependency.depends_on_task_id == by_key[dep].id,
                )
            )
            if exists is None:
                db.add(
                    TaskDependency(
                        tenant_id=tenant_id,
                        execution_id=execution_id,
                        task_id=by_key[key].id,
                        depends_on_task_id=by_key[dep].id,
                    )
                )
    db.commit()


def set_status(
    db: Session,
    tenant_id: str,
    execution_id: str,
    task_key: str,
    status: str,
    result: dict | None = None,
) -> None:
    task = db.scalar(
        select(Task).where(
            Task.tenant_id == tenant_id,
            Task.execution_id == execution_id,
            Task.task_key == task_key,
        )
    )
    if task is not None:
        task.status = status
        if result is not None:
            task.result_json = result
        db.commit()


def list_tasks(db: Session, tenant_id: str, execution_id: str) -> list[Task]:
    return list(
        db.scalars(
            select(Task).where(
                Task.tenant_id == tenant_id, Task.execution_id == execution_id
            )
        )
    )
