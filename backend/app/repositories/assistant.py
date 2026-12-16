import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import (
    AssistantAction,
    AssistantCommitment,
    AssistantNotification,
    AssistantPreference,
    AssistantReminder,
    EventInbox,
    utcnow,
)
from app.repositories import executions as executions_repo
from app.schemas import ExecutionCreateRequest


class NotFound(Exception):
    pass


def ingest_event(
    db: Session,
    tenant_id: str,
    source: str,
    external_id: str,
    event_type: str,
    payload: dict[str, Any],
) -> tuple[EventInbox, bool]:
    existing = db.scalar(
        select(EventInbox).where(
            EventInbox.tenant_id == tenant_id,
            EventInbox.source == source,
            EventInbox.external_id == external_id,
        )
    )
    if existing is not None:
        return existing, False

    row = EventInbox(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        source=source,
        external_id=external_id,
        event_type=event_type,
        payload_json=payload,
        status="received",
        attempts=0,
        received_at=utcnow(),
    )
    db.add(row)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        existing = db.scalar(
            select(EventInbox).where(
                EventInbox.tenant_id == tenant_id,
                EventInbox.source == source,
                EventInbox.external_id == external_id,
            )
        )
        if existing is None:
            raise
        return existing, False
    db.refresh(row)
    return row, True


def list_inbox(
    db: Session, tenant_id: str, status: str | None = None, limit: int = 50
) -> list[EventInbox]:
    stmt = select(EventInbox).where(EventInbox.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(EventInbox.status == status)
    stmt = stmt.order_by(EventInbox.received_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def mark_status(db: Session, tenant_id: str, inbox_id: str, status: str) -> None:
    row = db.scalar(
        select(EventInbox).where(
            EventInbox.tenant_id == tenant_id, EventInbox.id == inbox_id
        )
    )
    if row is not None:
        row.status = status
        db.commit()


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def _create_commitment(
    db: Session,
    tenant_id: str,
    inbox: EventInbox,
    what: str,
    who: str | None,
    due_at: datetime | None,
    confidence: int,
) -> AssistantCommitment:
    now = utcnow()
    commitment = AssistantCommitment(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        source_event_id=inbox.id,
        who=who,
        what=str(what),
        due_at=due_at,
        status="open",
        confidence=confidence,
        evidence_ref=f"inbox:{inbox.id}",
        created_at=now,
    )
    db.add(commitment)
    if due_at is not None:
        db.add(
            AssistantReminder(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                commitment_id=commitment.id,
                schedule=due_at.isoformat(),
                channel="web",
                status="scheduled",
                created_at=now,
            )
        )
    return commitment


def process_inbox(
    db: Session, tenant_id: str, inbox_id: str, principal_id: str = "assistant"
) -> dict[str, Any]:
    """Route an inbox event: commitment | execution | draft.

    Idempotent: reprocessing the same inbox event returns the existing result.
    """
    row = db.scalar(
        select(EventInbox).where(
            EventInbox.tenant_id == tenant_id, EventInbox.id == inbox_id
        )
    )
    if row is None:
        raise NotFound("inbox event not found")

    existing_action = db.scalar(
        select(AssistantAction).where(
            AssistantAction.tenant_id == tenant_id,
            AssistantAction.source_event_id == inbox_id,
        )
    )
    existing_commitment = db.scalar(
        select(AssistantCommitment).where(
            AssistantCommitment.tenant_id == tenant_id,
            AssistantCommitment.source_event_id == inbox_id,
        )
    )
    if existing_action is not None or existing_commitment is not None:
        if row.status != "processed":
            row.status = "processed"
            db.commit()
        return {
            "route": "existing",
            "created": False,
            "commitment_id": existing_commitment.id if existing_commitment else None,
            "action_id": existing_action.id if existing_action else None,
            "execution_id": existing_action.execution_id if existing_action else None,
        }

    payload = row.payload_json or {}
    explicit = payload.get("commitment")
    if not isinstance(explicit, dict):
        explicit = {}

    action: AssistantAction | None = None
    commitment: AssistantCommitment | None = None

    if explicit:
        route = "commitment"
        commitment = _create_commitment(
            db,
            tenant_id,
            row,
            explicit.get("what") or payload.get("text") or "跟进事项",
            explicit.get("who"),
            _parse_dt(explicit.get("due_at")),
            int(explicit.get("confidence", 80)),
        )
    elif payload.get("require_execution") or row.event_type in {"task", "request"}:
        route = "execution"
        prompt = (
            payload.get("prompt")
            or payload.get("text")
            or f"{row.event_type} from {row.source}"
        )
        prefs = get_preferences(db, tenant_id, principal_id)
        autonomy = prefs.autonomy_level if prefs else "L1"
        if autonomy == "L1":
            # Suggest only: do not start an execution without confirmation.
            action = AssistantAction(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                source_event_id=row.id,
                action_type="execution",
                risk="medium",
                status="proposed",
                result_json={"inbox_id": row.id, "prompt": str(prompt)},
                created_at=utcnow(),
            )
            db.add(action)
        else:
            execution = executions_repo.create_execution(
                db,
                tenant_id,
                principal_id,
                ExecutionCreateRequest(
                    prompt=str(prompt),
                    input={"source": "assistant", "inbox_id": row.id},
                ),
                idempotency_key=f"assistant:{row.id}",
            )
            action = AssistantAction(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                source_event_id=row.id,
                execution_id=execution.id,
                action_type="execution",
                risk="medium",
                status="created",
                result_json={"inbox_id": row.id},
                created_at=utcnow(),
            )
            db.add(action)
    elif payload.get("draft") or payload.get("needs_reply"):
        route = "draft"
        draft_text = payload.get("draft") or f"关于「{payload.get('text', '')}」的回复草稿：……"
        action = AssistantAction(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            source_event_id=row.id,
            action_type="draft",
            risk="low",
            status="proposed",
            result_json={"inbox_id": row.id, "draft": draft_text},
            created_at=utcnow(),
        )
        db.add(action)
    else:
        route = "commitment"
        commitment = _create_commitment(
            db,
            tenant_id,
            row,
            payload.get("text") or payload.get("subject") or f"{row.event_type} from {row.source}",
            payload.get("who"),
            None,
            50,
        )

    row.status = "processed"
    db.commit()

    return {
        "route": route,
        "created": True,
        "commitment_id": commitment.id if commitment else None,
        "action_id": action.id if action else None,
        "execution_id": action.execution_id if action else None,
    }


def list_commitments(
    db: Session, tenant_id: str, status: str | None = None, limit: int = 50
) -> list[AssistantCommitment]:
    stmt = select(AssistantCommitment).where(AssistantCommitment.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(AssistantCommitment.status == status)
    stmt = stmt.order_by(AssistantCommitment.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def list_actions(
    db: Session, tenant_id: str, status: str | None = None, limit: int = 50
) -> list[AssistantAction]:
    stmt = select(AssistantAction).where(AssistantAction.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(AssistantAction.status == status)
    stmt = stmt.order_by(AssistantAction.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def list_reminders(
    db: Session, tenant_id: str, status: str | None = None, limit: int = 50
) -> list[AssistantReminder]:
    stmt = select(AssistantReminder).where(AssistantReminder.tenant_id == tenant_id)
    if status:
        stmt = stmt.where(AssistantReminder.status == status)
    stmt = stmt.order_by(AssistantReminder.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def get_preferences(
    db: Session, tenant_id: str, principal_id: str | None = None
) -> AssistantPreference | None:
    stmt = select(AssistantPreference).where(
        AssistantPreference.tenant_id == tenant_id
    )
    if principal_id:
        stmt = stmt.where(AssistantPreference.principal_id == principal_id)
    stmt = stmt.order_by(AssistantPreference.updated_at.desc()).limit(1)
    return db.scalar(stmt)


def upsert_preferences(
    db: Session,
    tenant_id: str,
    principal_id: str,
    autonomy_level: str | None = None,
    channels: list[str] | None = None,
    quiet_hours: dict | None = None,
    daily_cap: int | None = None,
    channel_config: dict[str, Any] | None = None,
) -> AssistantPreference:
    pref = db.scalar(
        select(AssistantPreference).where(
            AssistantPreference.tenant_id == tenant_id,
            AssistantPreference.principal_id == principal_id,
        )
    )
    if pref is None:
        pref = AssistantPreference(
            tenant_id=tenant_id,
            principal_id=principal_id,
            autonomy_level=autonomy_level or "L1",
            channels_json=channels if channels is not None else ["web"],
            channel_config_json=channel_config or {},
            quiet_hours_json=quiet_hours,
            daily_cap=daily_cap if daily_cap is not None else 5,
        )
        db.add(pref)
    else:
        if autonomy_level is not None:
            pref.autonomy_level = autonomy_level
        if channels is not None:
            pref.channels_json = channels
        if quiet_hours is not None:
            pref.quiet_hours_json = quiet_hours
        if daily_cap is not None:
            pref.daily_cap = daily_cap
        if channel_config is not None:
            pref.channel_config_json = channel_config
        pref.updated_at = utcnow()
    db.commit()
    db.refresh(pref)
    return pref


def count_sent_today(db: Session, tenant_id: str, now: datetime) -> int:
    start = datetime(now.year, now.month, now.day)
    value = db.scalar(
        select(func.count())
        .select_from(AssistantReminder)
        .where(
            AssistantReminder.tenant_id == tenant_id,
            AssistantReminder.status == "sent",
            AssistantReminder.sent_at >= start,
        )
    )
    return int(value or 0)


def should_auto_process(payload: Any, event_type: str | None = None) -> bool:
    if not isinstance(payload, dict):
        return False
    if any(
        payload.get(key)
        for key in ("commitment", "require_execution", "draft", "needs_reply")
    ):
        return True
    return (event_type or "") in {"task", "request"}

def list_notifications(
    db: Session,
    tenant_id: str,
    status: str | None = None,
    channel: str | None = None,
    unread: bool | None = None,
    limit: int = 100,
) -> list[AssistantNotification]:
    stmt = select(AssistantNotification).where(
        AssistantNotification.tenant_id == tenant_id
    )
    if status:
        stmt = stmt.where(AssistantNotification.status == status)
    if channel:
        stmt = stmt.where(AssistantNotification.channel == channel)
    if unread is True:
        stmt = stmt.where(AssistantNotification.read_at.is_(None))
    elif unread is False:
        stmt = stmt.where(AssistantNotification.read_at.is_not(None))
    stmt = stmt.order_by(AssistantNotification.created_at.desc()).limit(limit)
    return list(db.scalars(stmt))


def get_notification(
    db: Session, tenant_id: str, notification_id: str
) -> AssistantNotification | None:
    return db.scalar(
        select(AssistantNotification).where(
            AssistantNotification.tenant_id == tenant_id,
            AssistantNotification.id == notification_id,
        )
    )


def mark_notification_read(
    db: Session, tenant_id: str, notification_id: str, now: datetime | None = None
) -> AssistantNotification | None:
    row = get_notification(db, tenant_id, notification_id)
    if row is None:
        return None
    if row.read_at is None:
        row.read_at = now or utcnow()
        db.commit()
        db.refresh(row)
    return row


def mark_all_notifications_read(
    db: Session, tenant_id: str, now: datetime | None = None
) -> int:
    rows = list(
        db.scalars(
            select(AssistantNotification).where(
                AssistantNotification.tenant_id == tenant_id,
                AssistantNotification.read_at.is_(None),
            )
        )
    )
    stamp = now or utcnow()
    for row in rows:
        row.read_at = stamp
    db.commit()
    return len(rows)


def unread_notification_count(db: Session, tenant_id: str) -> int:
    value = db.scalar(
        select(func.count())
        .select_from(AssistantNotification)
        .where(
            AssistantNotification.tenant_id == tenant_id,
            AssistantNotification.channel == "web",
            AssistantNotification.status == "sent",
            AssistantNotification.read_at.is_(None),
        )
    )
    return int(value or 0)
