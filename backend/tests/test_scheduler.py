from datetime import datetime, timedelta

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.models import Execution
from app.repositories import schedules as schedule_repo
from app.services.scheduler import backfill_schedule, next_run, run_due_schedules


def make_session():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_next_run_is_in_future():
    base = datetime(2026, 12, 14, 10, 0, 0)
    assert next_run("*/5 * * * *", base) > base


def test_occurrence_dedupe():
    db = make_session()
    schedule = schedule_repo.create_schedule(
        db, "t1", "daily", "*/5 * * * *", "UTC", {"prompt": "x"}, None, None,
        datetime(2026, 12, 14, 10, 0, 0),
    )
    first = schedule_repo.claim_occurrence(
        db, "t1", schedule.id, datetime(2026, 12, 14, 10, 0, 0), "occ-1"
    )
    second = schedule_repo.claim_occurrence(
        db, "t1", schedule.id, datetime(2026, 12, 14, 10, 0, 0), "occ-1"
    )
    assert first is not None
    assert second is None


def test_run_due_schedule_creates_execution():
    db = make_session()
    now = datetime(2026, 12, 14, 10, 5, 0)
    schedule = schedule_repo.create_schedule(
        db, "t1", "daily", "*/5 * * * *", "UTC", {"prompt": "生成日报"}, None, None,
        now - timedelta(minutes=1),
    )
    result = run_due_schedules(db, now=now)
    assert result["triggered"] == 1

    db.refresh(schedule)
    assert schedule.next_run_at is not None and schedule.next_run_at > now
    runs = schedule_repo.list_schedules(db, "t1")
    assert any(s.id == schedule.id for s in runs)
    assert db.query(Execution).count() == 1


def test_next_run_applies_timezone():
    base = datetime(2026, 1, 1, 0, 0, 0)
    occurrence = next_run("0 9 * * *", base, "Asia/Shanghai")
    assert occurrence == datetime(2026, 1, 1, 1, 0, 0)


def test_backfill_is_idempotent():
    db = make_session()
    schedule = schedule_repo.create_schedule(
        db, "t1", "five", "*/5 * * * *", "UTC", {"prompt": "x"}, None, None,
        datetime(2026, 1, 1, 0, 0, 0),
    )
    start = datetime(2026, 1, 1, 0, 0, 0)
    end = datetime(2026, 1, 1, 0, 10, 0)
    first = backfill_schedule(db, "t1", schedule.id, start, end)
    assert first["triggered"] == 2
    assert db.query(Execution).count() == 2

    second = backfill_schedule(db, "t1", schedule.id, start, end)
    assert second["triggered"] == 0
    assert second["skipped"] == 2
    assert db.query(Execution).count() == 2


def test_run_due_schedule_catches_up_missed_occurrences(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "scheduler_max_catchup_occurrences", 10)
    db = make_session()
    now = datetime(2026, 1, 1, 10, 12, 0)
    schedule = schedule_repo.create_schedule(
        db,
        "t1",
        "five",
        "*/5 * * * *",
        "UTC",
        {"prompt": "x"},
        None,
        None,
        datetime(2026, 1, 1, 10, 0, 0),
    )
    result = run_due_schedules(db, now=now)
    assert result["triggered"] == 3
    assert db.query(Execution).count() == 3
    db.refresh(schedule)
    assert schedule.next_run_at == datetime(2026, 1, 1, 10, 15, 0)


def test_run_due_schedule_respects_catchup_limit(monkeypatch):
    from app.config import settings

    monkeypatch.setattr(settings, "scheduler_max_catchup_occurrences", 2)
    db = make_session()
    now = datetime(2026, 1, 1, 10, 12, 0)
    schedule = schedule_repo.create_schedule(
        db,
        "t1",
        "five",
        "*/5 * * * *",
        "UTC",
        {"prompt": "x"},
        None,
        None,
        datetime(2026, 1, 1, 10, 0, 0),
    )
    result = run_due_schedules(db, now=now)
    assert result["triggered"] == 2
    assert db.query(Execution).count() == 2
    db.refresh(schedule)
    assert schedule.next_run_at == datetime(2026, 1, 1, 10, 10, 0)
