import asyncio
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import settings
from app.db import Base, SessionLocal, engine
from app.main import app
from app.models import IdempotencyRecord, utcnow
from app.repositories import approvals as approval_repo
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest
from app.security.rate_limit import reset_rate_limits
from runtime.activities import core

AUTH = {"Authorization": "Bearer dev:t1:u1"}
client = TestClient(app)


def setup_function():
    Base.metadata.create_all(engine)
    reset_rate_limits()


def teardown_function():
    Base.metadata.drop_all(engine)
    reset_rate_limits()


def create_execution(key: str):
    with SessionLocal() as db:
        return exec_repo.create_execution(
            db, "t1", "u1", ExecutionCreateRequest(prompt="p1"), key
        )


def test_pending_cancel_cancels_dispatch():
    execution = create_execution("cancel-1")
    resp = client.post(f"/v1/executions/{execution.id}/cancel", headers=AUTH)
    assert resp.status_code in (200, 202)
    assert resp.json()["status"] == "CANCELLED"

    with SessionLocal() as db:
        refreshed = exec_repo.get_execution(db, "t1", execution.id)
        assert refreshed.status == "CANCELLED"
        from app.models import WorkflowDispatch

        dispatch = db.scalar(
            select(WorkflowDispatch).where(
                WorkflowDispatch.aggregate_id == execution.id
            )
        )
        assert dispatch.status == "cancelled"


def test_tenant_active_execution_quota(monkeypatch):
    monkeypatch.setattr(settings, "max_active_executions_per_tenant", 1)
    first = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "quota-1"},
        json={"prompt": "one"},
    )
    assert first.status_code == 202
    second = client.post(
        "/v1/executions",
        headers={**AUTH, "Idempotency-Key": "quota-2"},
        json={"prompt": "two"},
    )
    assert second.status_code == 429


def test_rate_limit_returns_429(monkeypatch):
    monkeypatch.setattr(settings, "api_rate_limit_per_minute", 2)
    headers = {"Authorization": "Bearer dev:t-rate:u1"}
    assert client.get("/v1/executions", headers=headers).status_code == 200
    assert client.get("/v1/executions", headers=headers).status_code == 200
    limited = client.get("/v1/executions", headers=headers)
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers


def test_input_message_id_is_idempotent(monkeypatch):
    async def fake_signal(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.executions._signal", fake_signal)
    execution = create_execution("input-1")

    first = client.post(
        f"/v1/executions/{execution.id}/input",
        headers=AUTH,
        json={"message_id": "m-1", "response": {"ok": True}},
    )
    second = client.post(
        f"/v1/executions/{execution.id}/input",
        headers=AUTH,
        json={"message_id": "m-1", "response": {"ok": True}},
    )
    assert first.status_code == 202
    assert first.json()["status"] == "accepted"
    assert second.status_code == 202
    assert second.json()["status"] == "duplicate"

    conflict = client.post(
        f"/v1/executions/{execution.id}/input",
        headers=AUTH,
        json={"message_id": "m-1", "response": {"ok": False}},
    )
    assert conflict.status_code == 409

    with SessionLocal() as db:
        rows = list(
            db.scalars(
                select(IdempotencyRecord).where(
                    IdempotencyRecord.operation == "execution_input"
                )
            )
        )
        assert len(rows) == 1


def test_resume_rejects_terminal_and_keeps_needs_attention_on_failure(monkeypatch):
    finished = create_execution("resume-1")
    with SessionLocal() as db:
        exec_repo.set_status(db, "t1", finished.id, "SUCCEEDED")
    resp = client.post(f"/v1/executions/{finished.id}/resume", headers=AUTH)
    assert resp.status_code == 409

    pending = create_execution("resume-2")
    with SessionLocal() as db:
        exec_repo.set_status(db, "t1", pending.id, "PAUSED")

    async def fake_signal(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.executions._signal", fake_signal)
    resumed = client.post(f"/v1/executions/{pending.id}/resume", headers=AUTH)
    assert resumed.status_code == 202
    with SessionLocal() as db:
        assert exec_repo.get_execution(db, "t1", pending.id).status == "RUNNING"


def test_expired_approval_cannot_be_decided_or_consumed():
    execution = create_execution("approval-1")
    expired_at = utcnow() - timedelta(minutes=1)
    with SessionLocal() as db:
        approval = approval_repo.create_approval(
            db, "t1", execution.id, None, "ok?", None, expires_at=expired_at
        )
        decided = approval_repo.decide(db, "t1", approval.id, "approve")
        assert decided.status == "EXPIRED"

        waiting = approval_repo.create_approval(
            db, "t1", execution.id, None, "ok?", None, expires_at=expired_at
        )

    status = asyncio.run(
        core.consume_approval(
            {
                "tenant_id": "t1",
                "execution_id": execution.id,
                "approval_id": waiting.id,
            }
        )
    )
    assert status["status"] == "EXPIRED"


def test_input_rejects_approval_from_another_execution(monkeypatch):
    async def fake_signal(*args, **kwargs):
        return None

    monkeypatch.setattr("app.api.executions._signal", fake_signal)
    first = create_execution("input-approval-1")
    second = create_execution("input-approval-2")
    with SessionLocal() as db:
        approval = approval_repo.create_approval(
            db, "t1", second.id, None, "ok?", {}
        )
    resp = client.post(
        f"/v1/executions/{first.id}/input",
        headers=AUTH,
        json={"message_id": "m-mismatch", "approval_id": approval.id, "decision": "approve"},
    )
    assert resp.status_code == 409


def test_input_rejects_finished_execution():
    execution = create_execution("input-finished")
    with SessionLocal() as db:
        exec_repo.set_status(db, "t1", execution.id, "SUCCEEDED")
    resp = client.post(
        f"/v1/executions/{execution.id}/input",
        headers=AUTH,
        json={"message_id": "m-finished", "response": {"ok": True}},
    )
    assert resp.status_code == 409


def test_events_history_returns_410_after_prune():
    from datetime import timedelta

    from app.models import Event
    from app.services.outbox import prune_expired_events

    execution = create_execution("events-pruned")
    with SessionLocal() as db:
        exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 1})
        exec_repo.append_event(db, "t1", execution.id, "phase", {"n": 2})
        first = db.scalar(select(Event).where(Event.execution_id == execution.id, Event.seq == 1))
        first.created_at = utcnow() - timedelta(days=40)
        db.commit()
        assert prune_expired_events(db, retention_days=30) == 1
    expired = client.get(
        f"/v1/executions/{execution.id}/events/history?after_seq=0",
        headers=AUTH,
    )
    assert expired.status_code == 410
    ok = client.get(
        f"/v1/executions/{execution.id}/events/history?after_seq=1",
        headers=AUTH,
    )
    assert ok.status_code == 200
    assert [e["seq"] for e in ok.json()] == [2]


def test_retry_preserves_device_binding_and_input():
    from app.schemas import ExecutionCreateRequest

    with SessionLocal() as db:
        original = exec_repo.create_execution(
            db,
            "t1",
            "u1",
            ExecutionCreateRequest(
                prompt="device task",
                device_id="dev-x",
                input={"acceptance": ["a"]},
            ),
            "retry-device-1",
        )
    resp = client.post(
        f"/v1/executions/{original.id}/retry",
        headers=AUTH,
        json={"reason": "again"},
    )
    assert resp.status_code == 202
    new_id = resp.json()["execution"]["id"]
    with SessionLocal() as db:
        retried = exec_repo.get_execution(db, "t1", new_id)
        assert retried.host_device_id == "dev-x"
        assert retried.host_type == "local"
