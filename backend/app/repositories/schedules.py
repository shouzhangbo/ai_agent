import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import Schedule, ScheduleRun, utcnow


def create_schedule(
    db: Session,
    tenant_id: str,
    name: str,
    cron: str,
    timezone: str,
    input_template: dict[str, Any] | None,
    agent_profile_id: str | None,
    workspace_id: str | None,
    next_run_at: datetime | None,
) -> Schedule:
    schedule = Schedule(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        workspace_id=workspace_id,
        name=name,
        cron=cron,
        timezone=timezone or "UTC",
        status="active",
        input_template_json=input_template,
        agent_profile_id=agent_profile_id,
        next_run_at=next_run_at,
        created_at=utcnow(),
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def list_schedules(db: Session, tenant_id: str) -> list[Schedule]:
    return list(
        db.scalars(
            select(Schedule)
            .where(Schedule.tenant_id == tenant_id)
            .order_by(Schedule.created_at.desc())
        )
    )


def get_schedule(db: Session, tenant_id: str, schedule_id: str) -> Schedule | None:
    return db.scalar(
        select(Schedule).where(
            Schedule.tenant_id == tenant_id, Schedule.id == schedule_id
        )
    )


def due_schedules(db: Session, now: datetime) -> list[Schedule]:
    return list(
        db.scalars(
            select(Schedule).where(
                Schedule.status == "active", Schedule.next_run_at <= now
            )
        )
    )


def claim_occurrence(
    db: Session,
    tenant_id: str,
    schedule_id: str,
    scheduled_for: datetime,
    occurrence_key: str,
) -> ScheduleRun | None:
    existing = db.scalar(
        select(ScheduleRun).where(
            ScheduleRun.schedule_id == schedule_id,
            ScheduleRun.occurrence_key == occurrence_key,
        )
    )
    if existing is not None:
        return None
    run = ScheduleRun(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        schedule_id=schedule_id,
        scheduled_for=scheduled_for,
        occurrence_key=occurrence_key,
        status="CLAIMED",
        created_at=utcnow(),
    )
    db.add(run)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return None
    db.refresh(run)
    return run


def mark_run(
    db: Session, run: ScheduleRun, status: str, execution_id: str | None = None
) -> None:
    run.status = status
    run.execution_id = execution_id
    db.commit()


def set_next_run(db: Session, schedule: Schedule, next_run_at: datetime) -> None:
    schedule.next_run_at = next_run_at
    db.commit()


def update_schedule(
    db: Session, tenant_id: str, schedule_id: str, **fields
) -> Schedule | None:
    schedule = get_schedule(db, tenant_id, schedule_id)
    if schedule is None:
        return None
    for key, value in fields.items():
        if value is not None:
            setattr(schedule, key, value)
    db.commit()
    db.refresh(schedule)
    return schedule


def set_status(
    db: Session, tenant_id: str, schedule_id: str, status: str
) -> Schedule | None:
    schedule = get_schedule(db, tenant_id, schedule_id)
    if schedule is None:
        return None
    schedule.status = status
    db.commit()
    db.refresh(schedule)
    return schedule


def list_runs(
    db: Session, tenant_id: str, schedule_id: str, limit: int = 50
) -> list[ScheduleRun]:
    return list(
        db.scalars(
            select(ScheduleRun)
            .where(
                ScheduleRun.tenant_id == tenant_id,
                ScheduleRun.schedule_id == schedule_id,
            )
            .order_by(ScheduleRun.created_at.desc())
            .limit(limit)
        )
    )
