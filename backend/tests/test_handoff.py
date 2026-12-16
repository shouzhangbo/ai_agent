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


def test_task_package_includes_progress_deps_refs_and_approvals():
    from app.models import Approval, Artifact, MemoryItem, TaskDependency, UsageRecord
    from app.repositories import approvals as approval_repo
    from app.repositories import tasks as tasks_repo
    from app.services import memory

    db = make_session()
    execution = make_execution(db)
    tasks_repo.create_plan(
        db,
        "t1",
        execution.id,
        {
            "version": 1,
            "tasks": [
                {"key": "a", "title": "A"},
                {"key": "b", "title": "B", "dependsOn": ["a"], "onFailure": "continue"},
            ],
        },
    )
    tasks_repo.set_status(db, "t1", execution.id, "a", "SUCCEEDED", {"result": "done"})
    tasks_repo.set_status(db, "t1", execution.id, "b", "RUNNING")
    memory.remember(db, "t1", "u1", "pref", "x")
    approval = approval_repo.create_approval(db, "t1", execution.id, None, "ok?", {})
    approval_repo.decide(db, "t1", approval.id, "approve")
    db.add(
        Artifact(
            id="art-1",
            tenant_id="t1",
            execution_id=execution.id,
            object_key="s3://bucket/a.txt",
        )
    )
    db.add(
        UsageRecord(
            id="u-1",
            tenant_id="t1",
            execution_id=execution.id,
            kind="token",
            quantity=42,
        )
    )
    db.commit()

    package = handoff.build_task_package(db, "t1", execution.id)
    b_task = next(t for t in package["plan"]["tasks"] if t["key"] == "b")
    assert b_task["dependsOn"] == ["a"]
    assert b_task["onFailure"] == "continue"
    assert package["progress"]["completed"] == ["a"]
    assert package["progress"]["current"] == "b"
    assert package["progress"]["evidence"][0]["step"] == "a"
    assert package["context"]["tokenUsage"]["used"] == 42
    assert "memory:pref" in package["memoryRefs"]
    assert "s3://bucket/a.txt" in package["artifactRefs"]
    assert package["approvals"] == [{"approvalId": approval.id, "status": "approved"}]


def test_handoff_rejects_hash_mismatch_and_stale_epoch():
    db = make_session()
    execution = make_execution(db)
    record = handoff.start_handoff(db, "t1", execution.id, "local", "dev-1")
    record.package_json = {"tampered": True}
    db.commit()
    try:
        handoff.complete_handoff(db, "t1", record.id, True)
        raise AssertionError("expected hash mismatch")
    except handoff.HandoffError as exc:
        assert "hash" in str(exc)
    db.refresh(record)
    assert record.status == "rejected"

    record2 = handoff.start_handoff(db, "t1", execution.id, "local", "dev-1")
    execution = exec_repo.get_execution(db, "t1", execution.id)
    execution.host_epoch = 9
    db.commit()
    try:
        handoff.complete_handoff(db, "t1", record2.id, True)
        raise AssertionError("expected stale epoch")
    except handoff.HandoffError as exc:
        assert "stale" in str(exc)


def test_handoff_rollback_restores_source_and_fences_target():
    db = make_session()
    execution = make_execution(db)
    record = handoff.start_handoff(db, "t1", execution.id, "local", "dev-1")
    handoff.complete_handoff(db, "t1", record.id, True)
    rolled = handoff.rollback_handoff(db, "t1", record.id)
    refreshed = exec_repo.get_execution(db, "t1", execution.id)
    assert rolled.status == "rolled_back"
    assert refreshed.host_type == "cloud"
    assert refreshed.host_device_id is None
    assert refreshed.host_epoch == record.to_epoch + 1
    assert refreshed.status == "RUNNING"


def test_import_package_verifies_hash_and_is_idempotent():
    db = make_session()
    execution = make_execution(db)
    package = handoff.build_task_package(db, "t1", execution.id)
    digest = handoff.package_digest(package)
    try:
        handoff.import_task_package(db, "t1", package, expected_sha256="0" * 64)
        raise AssertionError("expected hash mismatch")
    except handoff.HandoffError as exc:
        assert "hash" in str(exc)

    first = handoff.import_task_package(db, "t1", package, expected_sha256=digest)
    second = handoff.import_task_package(db, "t1", package, expected_sha256=digest)
    assert first.host_epoch == 2
    assert second.host_epoch == 2
