from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from croniter import croniter
from sqlalchemy.orm import Session

from app.config import settings
from app.models import utcnow
from app.repositories import executions as exec_repo
from app.repositories import schedules as schedule_repo
from app.schemas import ExecutionCreateRequest


def _zone(name: str | None):
    try:
        return ZoneInfo(name or "UTC")
    except Exception:  # noqa: BLE001
        return timezone.utc


def next_run(cron: str, base: datetime, tz: str = "UTC") -> datetime:
    zone = _zone(tz)
    aware = base.replace(tzinfo=timezone.utc) if base.tzinfo is None else base
    local = aware.astimezone(zone)
    result = croniter(cron, local).get_next(datetime)
    if result.tzinfo is None:
        result = result.replace(tzinfo=zone)
    return result.astimezone(timezone.utc).replace(tzinfo=None)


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


def backfill_schedule(
    db: Session,
    tenant_id: str,
    schedule_id: str,
    start: datetime,
    end: datetime,
    limit: int = 100,
) -> dict[str, int]:
    schedule = schedule_repo.get_schedule(db, tenant_id, schedule_id)
    if schedule is None:
        raise ValueError("schedule not found")
    if start >= end:
        raise ValueError("start must be before end")
    limit = max(1, min(limit, 500))
    result = {"triggered": 0, "skipped": 0, "failed": 0}
    cursor = start
    while result["triggered"] + result["skipped"] + result["failed"] < limit:
        occurrence = next_run(schedule.cron, cursor, schedule.timezone)
        if occurrence > end:
            break
        occurrence_key = f"backfill:{occurrence.isoformat()}"
        run = schedule_repo.claim_occurrence(
            db, tenant_id, schedule_id, occurrence, occurrence_key
        )
        if run is None:
            result["skipped"] += 1
            cursor = occurrence
            continue
        try:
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
            result["triggered"] += 1
        except Exception:  # noqa: BLE001
            schedule_repo.mark_run(db, run, "FAILED")
            result["failed"] += 1
        cursor = occurrence
    return result


def _trigger_occurrence(
    db: Session, schedule, scheduled_for: datetime
) -> str:
    occurrence_key = scheduled_for.isoformat()
    run = schedule_repo.claim_occurrence(
        db, schedule.tenant_id, schedule.id, scheduled_for, occurrence_key
    )
    if run is None:
        return "skipped"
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
        return "triggered"
    except Exception:  # noqa: BLE001
        schedule_repo.mark_run(db, run, "FAILED")
        return "failed"


def run_due_schedules(db: Session, now: datetime | None = None) -> dict[str, int]:
    now = now or utcnow()
    result = {"triggered": 0, "skipped": 0, "failed": 0}
    max_catchup = max(1, int(settings.scheduler_max_catchup_occurrences))
    for schedule in schedule_repo.due_schedules(db, now):
        cursor = schedule.next_run_at or now
        attempted = 0
        while attempted < max_catchup and (
            cursor < now or (attempted == 0 and cursor <= now)
        ):
            outcome = _trigger_occurrence(db, schedule, cursor)
            result[outcome] += 1
            attempted += 1
            following = next_run(schedule.cron, cursor, schedule.timezone)
            if following <= cursor:
                break
            cursor = following
        if cursor > now or (attempted >= max_catchup and cursor <= now):
            next_at = cursor
        else:
            next_at = next_run(schedule.cron, max(cursor, now), schedule.timezone)
        schedule_repo.set_next_run(db, schedule, next_at)
    return result
