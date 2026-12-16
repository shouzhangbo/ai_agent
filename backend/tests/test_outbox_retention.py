import asyncio
from datetime import timedelta

from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import Event, Outbox, utcnow
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services.outbox import prune_expired_events, publish_pending


def make_session():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_outbox_retries_then_dead_letters():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="x"), "k-outbox"
    )
    exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 1})

    async def failing_publish(stream, fields):
        raise RuntimeError("redis down")

    first = asyncio.run(
        publish_pending(db, failing_publish, max_attempts=2)
    )
    assert first == {"published": 0, "failed": 1, "dead_lettered": 0}
    outbox = db.get(Outbox, db.scalar(select(Event.id)))
    assert outbox.attempts == 1
    assert "redis down" in outbox.last_error

    second = asyncio.run(
        publish_pending(db, failing_publish, max_attempts=2)
    )
    assert second["dead_lettered"] == 1
    third = asyncio.run(
        publish_pending(db, failing_publish, max_attempts=2)
    )
    assert third == {"published": 0, "failed": 0, "dead_lettered": 0}


def test_outbox_publishes_and_marks_done():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="x"), "k-outbox-2"
    )
    exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 1})
    sent = []

    async def publish(stream, fields):
        sent.append((stream, fields))

    result = asyncio.run(publish_pending(db, publish))
    assert result["published"] == 1
    assert sent[0][0] == "events"
    outbox = db.scalar(select(Outbox))
    assert outbox.published_at is not None


def test_prune_expired_events_updates_execution_watermark():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="x"), "k-retention"
    )
    exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 1})
    exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 2})
    events = list(db.scalars(select(Event).order_by(Event.seq)))
    old = utcnow() - timedelta(days=40)
    events[0].created_at = old
    db.commit()

    pruned = prune_expired_events(db, retention_days=30)
    assert pruned == 1
    db.refresh(execution)
    assert execution.events_pruned_seq == 1
    remaining = list(db.scalars(select(Event)))
    assert [e.seq for e in remaining] == [2]
    assert db.scalar(select(Outbox).where(Outbox.event_id == events[0].id)) is None
