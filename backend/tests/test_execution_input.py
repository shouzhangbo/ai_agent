from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

import app.models  # noqa: F401
from app.db import Base
from app.models import Approval
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services.execution_input import apply_input


def make_session():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def test_apply_input_decides_approval_and_is_idempotent():
    db = make_session()
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="x"), "k-input"
    )
    approval = approval_repo.create_approval(
        db, "t1", execution.id, None, "ok?", {}
    )

    refreshed, created = apply_input(
        db,
        "t1",
        execution.id,
        "msg-1",
        approval_id=approval.id,
        decision="approve",
        response={"note": "yes"},
    )
    assert created is True
    assert refreshed.status == "RUNNING"
    assert db.get(Approval, approval.id).status == "APPROVED"

    _, created_again = apply_input(db, "t1", execution.id, "msg-1")
    assert created_again is False
