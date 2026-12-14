from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.models import utcnow
from app.repositories import assistant as assistant_repo


def build_brief(
    db: Session, tenant_id: str, now: datetime | None = None
) -> dict:
    now = now or utcnow()
    soon = now + timedelta(days=1)
    commitments = assistant_repo.list_commitments(db, tenant_id, "open", 200)
    overdue = [
        c for c in commitments if c.due_at is not None and c.due_at < now
    ]
    due_soon = [
        c
        for c in commitments
        if c.due_at is not None and now <= c.due_at <= soon
    ]
    lines = ["今日简报"]
    if overdue:
        lines.append(f"逾期 {len(overdue)} 项：")
        lines.extend(f"- {c.what}" for c in overdue[:10])
    if due_soon:
        lines.append(f"今日到期 {len(due_soon)} 项：")
        lines.extend(f"- {c.what}" for c in due_soon[:10])
    if not overdue and not due_soon:
        lines.append("暂无到期事项。")
    return {
        "text": "\n".join(lines),
        "overdue": len(overdue),
        "due_soon": len(due_soon),
    }
