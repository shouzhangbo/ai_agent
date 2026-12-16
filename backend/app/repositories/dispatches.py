from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import WorkflowDispatch, utcnow


def claim_one(db: Session) -> WorkflowDispatch | None:
    dispatch = db.scalar(
        select(WorkflowDispatch)
        .where(WorkflowDispatch.status == "pending")
        .order_by(WorkflowDispatch.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if dispatch is None:
        db.rollback()
        return None
    dispatch.status = "submitting"
    dispatch.claimed_at = utcnow()
    dispatch.attempts = (dispatch.attempts or 0) + 1
    db.commit()
    return dispatch


def mark_submitted(db: Session, dispatch_id: str) -> None:
    dispatch = db.get(WorkflowDispatch, dispatch_id)
    if dispatch is None:
        return
    dispatch.status = "submitted"
    dispatch.submitted_at = utcnow()
    db.commit()


def mark_failed(db: Session, dispatch_id: str, error: str) -> None:
    dispatch = db.get(WorkflowDispatch, dispatch_id)
    if dispatch is None:
        return
    dispatch.status = "pending" if (dispatch.attempts or 0) < 5 else "failed"
    dispatch.last_error = error[:1000]
    db.commit()


def mark_cancelled(db: Session, dispatch_id: str) -> None:
    dispatch = db.get(WorkflowDispatch, dispatch_id)
    if dispatch is None:
        return
    dispatch.status = "cancelled"
    dispatch.cancel_requested_at = utcnow()
    db.commit()


def mark_cancelled_for_execution(db: Session, execution_id: str) -> int:
    rows = list(
        db.scalars(
            select(WorkflowDispatch).where(
                WorkflowDispatch.aggregate_id == execution_id,
                WorkflowDispatch.status.in_(("pending", "submitting")),
            )
        )
    )
    now = utcnow()
    for dispatch in rows:
        dispatch.status = "cancelled"
        dispatch.cancel_requested_at = now
    db.commit()
    return len(rows)


def recover_stuck_submitting(db: Session, older_than: datetime | None = None) -> int:
    stmt = select(WorkflowDispatch).where(
        WorkflowDispatch.status == "submitting"
    )
    if older_than is not None:
        stmt = stmt.where(WorkflowDispatch.claimed_at <= older_than)
    rows = list(db.scalars(stmt))
    for dispatch in rows:
        dispatch.status = "pending"
        dispatch.claimed_at = None
    if rows:
        db.commit()
    return len(rows)


def list_dead_lettered(db: Session, limit: int = 100) -> list[WorkflowDispatch]:
    return list(
        db.scalars(
            select(WorkflowDispatch)
            .where(WorkflowDispatch.status == "failed")
            .order_by(WorkflowDispatch.created_at.desc())
            .limit(limit)
        )
    )
