from app.db import Base, SessionLocal, engine
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.services import reconciler


def setup_function():
    Base.metadata.create_all(engine)


def teardown_function():
    Base.metadata.drop_all(engine)


def make_execution(key="rec-1", status="RUNNING"):
    with SessionLocal() as db:
        execution = exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="reconcile"), key
        )
        exec_repo.set_status(db, "t1", execution.id, status)
        return execution


def test_completed_temporal_without_result_needs_attention():
    execution = make_execution()
    with SessionLocal() as db:
        status = reconciler.reconcile_execution(
            db, "t1", execution.id, "COMPLETED"
        )
        refreshed = exec_repo.get_execution(db, "t1", execution.id)
    assert status == "NEEDS_ATTENTION"
    assert refreshed.error_json["code"] == "TEMPORAL_COMPLETED_UNSYNCED"


def test_failed_and_cancelled_propagate():
    execution = make_execution("rec-2")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(db, "t1", execution.id, "FAILED")
            == "FAILED"
        )

    execution = make_execution("rec-3")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(db, "t1", execution.id, "TERMINATED")
            == "CANCELLED"
        )


def test_recovering_becomes_running_and_terminal_is_sticky():
    execution = make_execution("rec-4", status="RECOVERING")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(db, "t1", execution.id, "RUNNING")
            == "RUNNING"
        )

    execution = make_execution("rec-5", status="SUCCEEDED")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(db, "t1", execution.id, "FAILED")
            == "SUCCEEDED"
        )
