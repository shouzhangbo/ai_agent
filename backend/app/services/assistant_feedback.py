import uuid
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import (
    AssistantAction,
    AssistantCommitment,
    AssistantNotification,
    AssistantPreference,
    AssistantReminder,
    utcnow,
)
from app.repositories import assistant as assistant_repo


def _feedback_info(row: AssistantAction) -> dict[str, Any]:
    data = row.result_json or {}
    return {
        "id": row.id,
        "kind": data.get("kind") or "general",
        "target_id": data.get("target_id"),
        "target_type": data.get("target_type"),
        "rating": data.get("rating"),
        "note": data.get("note"),
        "tags": data.get("tags") or [],
        "source_event_id": row.source_event_id,
        "created_at": row.created_at,
    }


def _resolve_target(
    db: Session, tenant_id: str, target_id: str | None
) -> tuple[str | None, str | None, dict[str, Any]]:
    if not target_id:
        return None, None, {}
    action = db.scalar(
        select(AssistantAction).where(
            AssistantAction.tenant_id == tenant_id,
            AssistantAction.id == target_id,
            AssistantAction.action_type != "feedback",
        )
    )
    if action is not None:
        return "action", action.source_event_id, {
            "action_type": action.action_type,
            "status": action.status,
        }
    commitment = db.scalar(
        select(AssistantCommitment).where(
            AssistantCommitment.tenant_id == tenant_id,
            AssistantCommitment.id == target_id,
        )
    )
    if commitment is not None:
        return "commitment", commitment.source_event_id, {
            "what": commitment.what,
            "status": commitment.status,
            "confidence": commitment.confidence,
        }
    notification = db.scalar(
        select(AssistantNotification).where(
            AssistantNotification.tenant_id == tenant_id,
            AssistantNotification.id == target_id,
        )
    )
    if notification is not None:
        return "notification", notification.source_id, {
            "channel": notification.channel,
            "status": notification.status,
        }
    return None, None, {}


def record_feedback(
    db: Session,
    tenant_id: str,
    principal_id: str,
    *,
    kind: str,
    target_id: str | None = None,
    rating: int | None = None,
    note: str | None = None,
    tags: list[str] | None = None,
) -> AssistantAction:
    target_type, source_event_id, target_meta = _resolve_target(
        db, tenant_id, target_id
    )
    action = AssistantAction(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        source_event_id=source_event_id,
        action_type="feedback",
        risk="low",
        status="recorded",
        result_json={
            "kind": kind,
            "target_id": target_id,
            "target_type": target_type,
            "target_meta": target_meta,
            "rating": rating,
            "note": note,
            "tags": tags or [],
            "principal_id": principal_id,
        },
        created_at=utcnow(),
    )
    db.add(action)
    db.commit()
    db.refresh(action)
    return action


def list_feedback(
    db: Session,
    tenant_id: str,
    *,
    kind: str | None = None,
    target_id: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    rows = list(
        db.scalars(
            select(AssistantAction)
            .where(
                AssistantAction.tenant_id == tenant_id,
                AssistantAction.action_type == "feedback",
            )
            .order_by(AssistantAction.created_at.desc())
            .limit(500)
        )
    )
    result = []
    for row in rows:
        info = _feedback_info(row)
        if kind and info["kind"] != kind:
            continue
        if target_id and info["target_id"] != target_id:
            continue
        result.append(info)
        if len(result) >= limit:
            break
    return result


def _rating_stats(ratings: list[int]) -> dict[str, Any]:
    total = len(ratings)
    positive = sum(1 for r in ratings if r >= 4)
    negative = sum(1 for r in ratings if r <= 2)
    neutral = sum(1 for r in ratings if r == 3)
    return {
        "count": total,
        "positive": positive,
        "negative": negative,
        "neutral": neutral,
        "average_rating": round(sum(ratings) / total, 2) if total else None,
        "positive_rate": round(positive / total, 3) if total else None,
        "negative_rate": round(negative / total, 3) if total else None,
    }


def feedback_summary(
    db: Session,
    tenant_id: str,
    *,
    since: datetime | None = None,
    principal_id: str | None = None,
) -> dict[str, Any]:
    rows = list(
        db.scalars(
            select(AssistantAction).where(
                AssistantAction.tenant_id == tenant_id,
                AssistantAction.action_type == "feedback",
            )
        )
    )
    ratings: list[int] = []
    by_kind: dict[str, dict[str, Any]] = {}
    by_target: dict[str, int] = {}
    total = 0
    for row in rows:
        if since is not None and row.created_at < since:
            continue
        info = _feedback_info(row)
        data = row.result_json or {}
        if principal_id and data.get("principal_id") != principal_id:
            continue
        total += 1
        rating = info["rating"]
        if isinstance(rating, int):
            ratings.append(rating)
        kind = info["kind"]
        stats = by_kind.setdefault(kind, {"ratings": [], **{}})
        if isinstance(rating, int):
            stats["ratings"].append(rating)
        target_type = info["target_type"] or "unknown"
        by_target[target_type] = by_target.get(target_type, 0) + 1
    normalized_kinds = {}
    for kind, stats in by_kind.items():
        normalized_kinds[kind] = _rating_stats(stats["ratings"])
    return {
        "total": total,
        **_rating_stats(ratings),
        "by_kind": normalized_kinds,
        "by_target_type": by_target,
    }


def _recommendations(
    summary: dict[str, Any],
    commitment_stats: dict[str, Any],
    notification_stats: dict[str, dict[str, Any]],
) -> list[dict[str, str]]:
    recommendations: list[dict[str, str]] = []
    by_kind = summary.get("by_kind", {})

    def kind_stats(*kinds: str) -> dict[str, Any]:
        count = 0
        negative = 0
        positive = 0
        for kind in kinds:
            stat = by_kind.get(kind)
            if stat:
                count += stat["count"]
                negative += stat["negative"]
                positive += stat["positive"]
        return {"count": count, "negative": negative, "positive": positive}

    extraction = kind_stats("extraction", "commitment")
    if extraction["count"] >= 2 and extraction["negative"] / max(1, extraction["count"]) >= 0.4:
        recommendations.append(
            {
                "type": "review_extraction",
                "message": "承诺抽取负反馈偏多，建议复核抽取规则并保持低自主等级",
            }
        )
    interruptions = kind_stats("reminder", "notification", "interruption")
    if interruptions["count"] >= 2 and interruptions["negative"] / max(1, interruptions["count"]) >= 0.4:
        recommendations.append(
            {
                "type": "reduce_interruptions",
                "message": "提醒打扰负反馈偏多，建议降低每日上限或收紧静默时段",
            }
        )
    automation = kind_stats("draft", "action")
    if automation["count"] >= 2 and automation["negative"] / max(1, automation["count"]) >= 0.4:
        recommendations.append(
            {
                "type": "tighten_automation",
                "message": "自动动作负反馈偏多，建议回落至建议级（L1）并关闭自动发送",
            }
        )
    if commitment_stats["total"] >= 2 and commitment_stats["low_confidence"] / max(
        1, commitment_stats["total"]
    ) >= 0.5:
        recommendations.append(
            {
                "type": "review_low_confidence",
                "message": "低置信承诺占比较高，建议人工确认后再推进",
            }
        )
    failed = sum(stat.get("failed", 0) for stat in notification_stats.values())
    attempted = sum(
        stat.get("sent", 0) + stat.get("failed", 0)
        for stat in notification_stats.values()
    )
    if attempted >= 2 and failed / attempted >= 0.2:
        recommendations.append(
            {
                "type": "check_channels",
                "message": "通知渠道失败率偏高，建议检查渠道配置或设备在线状态",
            }
        )
    if (
        not recommendations
        and summary["count"] >= 2
        and summary["negative"] == 0
        and summary["positive"] >= 2
    ):
        recommendations.append(
            {"type": "keep_current", "message": "反馈整体正向，可保持当前配置"}
        )
    return recommendations


def evaluate_assistant(
    db: Session,
    tenant_id: str,
    *,
    now: datetime | None = None,
    days: int = 30,
) -> dict[str, Any]:
    now = now or utcnow()
    since = now - timedelta(days=days)
    summary = feedback_summary(db, tenant_id, since=since)

    commitments = list(
        db.scalars(
            select(AssistantCommitment).where(
                AssistantCommitment.tenant_id == tenant_id,
                AssistantCommitment.created_at >= since,
            )
        )
    )
    open_commitments = [c for c in commitments if c.status == "open"]
    overdue = [
        c
        for c in open_commitments
        if c.due_at is not None and c.due_at < now
    ]
    low_confidence = [c for c in commitments if (c.confidence or 0) < 60]
    commitment_stats = {
        "total": len(commitments),
        "open": len(open_commitments),
        "done": sum(1 for c in commitments if c.status == "done"),
        "overdue": len(overdue),
        "low_confidence": len(low_confidence),
    }

    reminders = list(
        db.scalars(
            select(AssistantReminder).where(
                AssistantReminder.tenant_id == tenant_id,
                AssistantReminder.created_at >= since,
            )
        )
    )
    reminder_stats: dict[str, int] = {}
    for reminder in reminders:
        reminder_stats[reminder.status] = reminder_stats.get(reminder.status, 0) + 1

    actions = list(
        db.scalars(
            select(AssistantAction).where(
                AssistantAction.tenant_id == tenant_id,
                AssistantAction.action_type != "feedback",
                AssistantAction.created_at >= since,
            )
        )
    )
    action_stats: dict[str, dict[str, int]] = {}
    for action in actions:
        bucket = action_stats.setdefault(action.action_type, {})
        bucket[action.status] = bucket.get(action.status, 0) + 1

    notifications = list(
        db.scalars(
            select(AssistantNotification).where(
                AssistantNotification.tenant_id == tenant_id,
                AssistantNotification.created_at >= since,
            )
        )
    )
    notification_stats: dict[str, dict[str, Any]] = {}
    for row in notifications:
        stat = notification_stats.setdefault(
            row.channel,
            {"total": 0, "sent": 0, "skipped": 0, "failed": 0, "pending": 0},
        )
        stat["total"] += 1
        stat[row.status] = stat.get(row.status, 0) + 1

    recommendations = _recommendations(
        summary, commitment_stats, notification_stats
    )
    return {
        "generated_at": now.isoformat(),
        "window_days": days,
        "feedback": summary,
        "commitments": commitment_stats,
        "reminders": reminder_stats,
        "actions": action_stats,
        "notifications": notification_stats,
        "recommendations": recommendations,
    }


def _pref_summary(pref: AssistantPreference) -> dict[str, Any]:
    return {
        "autonomy_level": pref.autonomy_level,
        "channels": pref.channels_json if pref.channels_json is not None else ["web"],
        "quiet_hours": pref.quiet_hours_json,
        "daily_cap": pref.daily_cap,
    }


def apply_recommendations(
    db: Session,
    tenant_id: str,
    principal_id: str,
    *,
    now: datetime | None = None,
    days: int = 30,
) -> dict[str, Any]:
    report = evaluate_assistant(db, tenant_id, now=now, days=days)
    rec_types = {item["type"] for item in report["recommendations"]}
    pref = assistant_repo.get_preferences(db, tenant_id, principal_id)
    if pref is None:
        pref = assistant_repo.upsert_preferences(db, tenant_id, principal_id)
    applied: list[dict[str, Any]] = []

    if "reduce_interruptions" in rec_types and pref.daily_cap > 1:
        previous = pref.daily_cap
        pref.daily_cap = max(1, pref.daily_cap - 1)
        applied.append(
            {"type": "reduce_interruptions", "daily_cap": [previous, pref.daily_cap]}
        )
    if (
        "tighten_automation" in rec_types or "review_extraction" in rec_types
    ) and (pref.autonomy_level != "L1" or "auto_send" in (pref.channels_json or [])):
        previous_level = pref.autonomy_level
        previous_channels = list(pref.channels_json or [])
        pref.autonomy_level = "L1"
        pref.channels_json = [
            channel for channel in previous_channels if channel != "auto_send"
        ]
        applied.append(
            {
                "type": "downgrade_autonomy",
                "autonomy_level": [previous_level, pref.autonomy_level],
                "removed_channels": ["auto_send"]
                if "auto_send" in previous_channels
                else [],
            }
        )
    if applied:
        pref.updated_at = utcnow()
        db.commit()
        db.refresh(pref)
    return {
        "applied": applied,
        "recommendations": report["recommendations"],
        "preferences": _pref_summary(pref),
    }
