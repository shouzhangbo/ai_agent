from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services import handoff


def make_session():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)()


def make_execution(db):
    execution = exec_repo.create_execution(
        db, "t1", "u1", ExecutionCreateRequest(prompt="生成季度报告"), "k-handoff"
    )
    return execution


def test_build_task_package():
    db = make_session()
    execution = make_execution(db)
    package = handoff.build_task_package(db, "t1", execution.id)
    assert package["executionId"] == execution.id
    assert package["epoch"] == 1
    assert package["goal"] == "生成季度报告"


def test_handoff_accept_increments_epoch_and_fences_old():
    db = make_session()
    execution = make_execution(db)
    assert handoff.is_current_epoch(db, "t1", execution.id, 1)

    record = handoff.start_handoff(db, "t1", execution.id, "local", "dev-1")
    assert record.to_epoch == 2
    handoff.complete_handoff(db, "t1", record.id, True)

    assert not handoff.is_current_epoch(db, "t1", execution.id, 1)
    assert handoff.is_current_epoch(db, "t1", execution.id, 2)


def test_handoff_reject_keeps_epoch():
    db = make_session()
    execution = make_execution(db)
    record = handoff.start_handoff(db, "t1", execution.id, "local", "dev-1")
    handoff.complete_handoff(db, "t1", record.id, False)

    assert handoff.is_current_epoch(db, "t1", execution.id, 1)
    refreshed = exec_repo.get_execution(db, "t1", execution.id)
    assert refreshed.host_epoch == 1
    assert refreshed.host_type == "cloud"


def test_import_task_package_moves_host_to_cloud():
    db = make_session()
    execution = make_execution(db)
    package = handoff.build_task_package(db, "t1", execution.id)
    package["epoch"] = 3

    imported = handoff.import_task_package(db, "t1", package)
    assert imported.host_type == "cloud"
    assert imported.host_epoch == 4
