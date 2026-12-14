import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.repositories import executions as repo
from app.schemas import ExecutionCreateRequest


def make_engine():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return engine


def test_create_execution_idempotent_and_conflict():
    engine = make_engine()
    Session = sessionmaker(bind=engine, expire_on_commit=False)
    db = Session()
    req = ExecutionCreateRequest(prompt="x")
    first = repo.create_execution(db, "t1", "u1", req, "key-1")
    second = repo.create_execution(db, "t1", "u1", req, "key-1")
    assert first.id == second.id

    with pytest.raises(repo.IdempotencyConflict):
        repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="y"), "key-1"
        )


def test_event_seq_continues_across_sessions():
    engine = make_engine()
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    db1 = Session()
    execution = repo.create_execution(
        db1, "t1", "u1", ExecutionCreateRequest(prompt="x"), "key-2"
    )
    assert repo.append_event(db1, "t1", execution.id, "phase_update", {"phase": "a"}) == 1
    assert repo.append_event(db1, "t1", execution.id, "phase_update", {"phase": "b"}) == 2
    db1.close()

    # Simulated process restart: new session on the same database.
    db2 = Session()
    seq = repo.append_event(db2, "t1", execution.id, "phase_update", {"phase": "c"})
    assert seq == 3
