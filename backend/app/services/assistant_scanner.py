from datetime import datetime
from typing import Any, Awaitable, Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import AssistantCommitment, AssistantReminder, utcnow
from app.repositories import assistant as assistant_repo
from app.services import assistant_policy, notifier

Sender = Callable[[str], Awaitable[str]]


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).replace(tzinfo=None)
    except ValueError:
        return None


def format_reminder(commitment: AssistantCommitment | None, schedule: str) -> str:
    what = commitment.what if commitment is not None else "待办提醒"
    return f"【提醒】{what}（计划时间：{schedule}）"


async def scan_once(
    db: Session, now: datetime | None = None, send: Sender | None = None
) -> dict[str, int]:
    """Deliver due reminders, honoring quiet hours and the daily cap."""
    now = now or utcnow()
    send = send or notifier.send_text
    result = {"sent": 0, "skipped": 0, "deferred": 0, "failed": 0}

    reminders = list(
        db.scalars(
            select(AssistantReminder)
            .where(AssistantReminder.status == "scheduled")
            .order_by(AssistantReminder.created_at)
            .limit(200)
        )
    )
    for reminder in reminders:
        schedule = _parse_dt(reminder.schedule)
        if schedule is None or schedule > now:
            continue

        commitment = (
            db.get(AssistantCommitment, reminder.commitment_id)
            if reminder.commitment_id
            else None
        )
        prefs = assistant_repo.get_preferences(db, reminder.tenant_id)

        if assistant_policy.in_quiet_hours(
            prefs.quiet_hours_json if prefs else None, now
        ):
            reminder.attempts = (reminder.attempts or 0) + 1
            reminder.last_error = "quiet_hours"
            db.commit()
            result["deferred"] += 1
            continue

        cap = prefs.daily_cap if prefs else 5
        sent_today = assistant_repo.count_sent_today(db, reminder.tenant_id, now)
        if not assistant_policy.within_daily_cap(sent_today, cap):
            reminder.attempts = (reminder.attempts or 0) + 1
            reminder.last_error = "daily_cap"
            db.commit()
            result["deferred"] += 1
            continue

        outcome = await send(format_reminder(commitment, reminder.schedule or ""))
        reminder.attempts = (reminder.attempts or 0) + 1
        if outcome == "sent":
            reminder.status = "sent"
            reminder.sent_at = now
            reminder.last_error = None
            result["sent"] += 1
        elif outcome == "skipped":
            reminder.status = "skipped"
            reminder.last_error = "notifier_unconfigured"
            result["skipped"] += 1
        else:
            reminder.last_error = "send_failed"
            result["failed"] += 1
        db.commit()

    return result
