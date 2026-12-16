import json
from datetime import datetime
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import Event, Execution, Outbox, utcnow
from app.repositories import executions as exec_repo

Publisher = Callable[[str, dict[str, Any]], Awaitable[Any]]


def _payload(event: Event) -> str:
    return json.dumps(
        {
            "eventId": event.id,
            "executionId": event.execution_id,
            "seq": event.seq,
            "type": event.type,
            "payload": event.payload_json,
        },
        ensure_ascii=False,
    )


async def publish_pending(
    db: Session,
    publish: Publisher,
    stream: str = "events",
    limit: int = 100,
    max_attempts: int | None = None,
) -> dict[str, int]:
    max_attempts = int(max_attempts or settings.relay_max_attempts)
    rows = db.execute(
        select(Outbox, Event)
        .join(Event, Event.id == Outbox.event_id)
        .where(
            Outbox.published_at.is_(None),
            Outbox.attempts < max_attempts,
        )
        .order_by(Outbox.event_id)
        .limit(limit)
    ).all()
    counts = {"published": 0, "failed": 0, "dead_lettered": 0}
    for outbox, event in rows:
        payload = _payload(event)
        try:
            await publish(stream, {"data": payload})
            outbox.published_at = utcnow()
            outbox.last_error = None
            counts["published"] += 1
        except Exception as exc:  # noqa: BLE001
            outbox.attempts = (outbox.attempts or 0) + 1
            outbox.last_error = str(exc)[:1000]
            if outbox.attempts >= max_attempts:
                counts["dead_lettered"] += 1
            else:
                counts["failed"] += 1
        db.commit()
    return counts


def prune_expired_events(
    db: Session,
    now: datetime | None = None,
    retention_days: int | None = None,
) -> int:
    now = now or utcnow()
    retention_days = int(
        retention_days if retention_days is not None else settings.event_retention_days
    )
    if retention_days <= 0:
        return 0
    cutoff = now - __import__("datetime").timedelta(days=retention_days)
    expired = list(
        db.scalars(select(Event).where(Event.created_at < cutoff))
    )
    if not expired:
        return 0
    max_by_execution: dict[str, int] = {}
    for event in expired:
        max_by_execution[event.execution_id] = max(
            max_by_execution.get(event.execution_id, 0), int(event.seq)
        )
    event_ids = [event.id for event in expired]
    db.execute(delete(Outbox).where(Outbox.event_id.in_(event_ids)))
    db.execute(delete(Event).where(Event.id.in_(event_ids)))
    for execution_id, max_seq in max_by_execution.items():
        execution = db.get(Execution, execution_id)
        if execution is not None:
            execution.events_pruned_seq = max(
                int(execution.events_pruned_seq or 0), max_seq
            )
    db.commit()
    return len(expired)
