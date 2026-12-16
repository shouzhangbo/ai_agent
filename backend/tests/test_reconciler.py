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


def test_completed_with_result_rebuilds_success_and_tasks():
    from app.repositories import tasks as tasks_repo

    execution = make_execution("rec-6")
    with SessionLocal() as db:
        tasks_repo.create_plan(
            db,
            "t1",
            execution.id,
            {"version": 1, "tasks": [{"key": "a", "title": "A"}, {"key": "b", "title": "B"}]},
        )
        status = reconciler.reconcile_execution(
            db,
            "t1",
            execution.id,
            "COMPLETED",
            workflow_result={"answer": "ok", "tasks": {"a": {"result": "ok"}, "b": {"error": "boom"}}},
        )
        refreshed = exec_repo.get_execution(db, "t1", execution.id)
        tasks = {t.task_key: t for t in tasks_repo.list_tasks(db, "t1", execution.id)}
    assert status == "SUCCEEDED"
    assert refreshed.result_json["answer"] == "ok"
    assert tasks["a"].status == "SUCCEEDED"
    assert tasks["b"].status == "FAILED"


def test_completed_cancelled_result_and_pause_sync():
    execution = make_execution("rec-7", status="PAUSING")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(
                db,
                "t1",
                execution.id,
                "RUNNING",
                workflow_state={"paused": True, "cancelled": False},
            )
            == "PAUSED"
        )
        assert (
            reconciler.reconcile_execution(
                db,
                "t1",
                execution.id,
                "RUNNING",
                workflow_state={"paused": False, "cancelled": False},
            )
            == "RUNNING"
        )

    cancelled = make_execution("rec-8")
    with SessionLocal() as db:
        assert (
            reconciler.reconcile_execution(
                db,
                "t1",
                cancelled.id,
                "COMPLETED",
                workflow_result={"status": "CANCELLED"},
            )
            == "CANCELLED"
        )


def test_unsettled_includes_paused_and_recovering_helper():
    paused = make_execution("rec-9", status="PAUSED")
    recovering = make_execution("rec-10", status="RUNNING")
    with SessionLocal() as db:
        count = exec_repo.mark_running_recovering(db)
        assert count >= 1
        ids = {e.id for e in exec_repo.list_unsettled_executions(db)}
    assert paused.id in ids
    assert recovering.id in ids


def test_dispatcher_recovers_stuck_submitting():
    from app.models import WorkflowDispatch
    from app.repositories import dispatches

    execution = make_execution("rec-11")
    with SessionLocal() as db:
        dispatch = db.query(WorkflowDispatch).filter_by(aggregate_id=execution.id).one()
        dispatch.status = "submitting"
        db.commit()
        assert dispatches.recover_stuck_submitting(db) >= 1
        db.refresh(dispatch)
        assert dispatch.status == "pending"
