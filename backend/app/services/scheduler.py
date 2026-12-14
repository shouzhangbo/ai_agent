from datetime import datetime

from croniter import croniter
from sqlalchemy.orm import Session

from app.models import utcnow
from app.repositories import executions as exec_repo
from app.repositories import schedules as schedule_repo
from app.schemas import ExecutionCreateRequest


def next_run(cron: str, base: datetime) -> datetime:
    return croniter(cron, base).get_next(datetime)


def trigger_now(db: Session, tenant_id: str, schedule_id: str) -> dict:
    schedule = schedule_repo.get_schedule(db, tenant_id, schedule_id)
    if schedule is None:
        raise ValueError("schedule not found")
    now = utcnow()
    occurrence_key = now.isoformat()
    run = schedule_repo.claim_occurrence(
        db, tenant_id, schedule_id, now, occurrence_key
    )
    if run is None:
        return {"status": "duplicate"}
    template = schedule.input_template_json or {}
    prompt = template.get("prompt") or f"scheduled task: {schedule.name}"
    execution = exec_repo.create_execution(
        db,
        tenant_id,
        "scheduler",
        ExecutionCreateRequest(
            prompt=str(prompt),
            workspace_id=schedule.workspace_id,
            agent_profile_id=schedule.agent_profile_id,
        ),
        idempotency_key=f"schedule:{schedule_id}:{occurrence_key}",
    )
    schedule_repo.mark_run(db, run, "EXECUTION_CREATED", execution.id)
    return {"status": "triggered", "run_id": run.id, "execution_id": execution.id}


def run_due_schedules(db: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    result = {"triggered": 0, "skipped": 0, "failed": 0}
    for schedule in schedule_repo.due_schedules(db, now):
        scheduled_for = schedule.next_run_at or now
        occurrence_key = scheduled_for.isoformat()
        run = schedule_repo.claim_occurrence(
            db, schedule.tenant_id, schedule.id, scheduled_for, occurrence_key
        )
        if run is None:
            result["skipped"] += 1
            continue
        try:
            template = schedule.input_template_json or {}
            prompt = template.get("prompt") or f"scheduled task: {schedule.name}"
            execution = exec_repo.create_execution(
                db,
                schedule.tenant_id,
                "scheduler",
                ExecutionCreateRequest(
                    prompt=str(prompt),
                    workspace_id=schedule.workspace_id,
                    agent_profile_id=schedule.agent_profile_id,
                ),
                idempotency_key=f"schedule:{schedule.id}:{occurrence_key}",
            )
            schedule_repo.mark_run(db, run, "EXECUTION_CREATED", execution.id)
            schedule_repo.set_next_run(
                db, schedule, next_run(schedule.cron, max(scheduled_for, now))
            )
            result["triggered"] += 1
        except Exception:  # noqa: BLE001
            schedule_repo.mark_run(db, run, "FAILED")
            result["failed"] += 1
    return result
