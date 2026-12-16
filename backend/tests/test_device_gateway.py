import asyncio

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.db import Base
from app.device.gateway import DeviceGateway
from app.repositories import devices as repo
from app.repositories import executions as exec_repo
from app.schemas import ExecutionCreateRequest


def make_factory():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


class FakeTransport:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, message: dict) -> None:
        self.sent.append(message)


def register_message(pending: list[str] | None = None) -> dict:
    return {
        "schemaVersion": 1,
        "protocolVersion": "1.0",
        "type": "register",
        "messageId": "m1",
        "traceId": "t1",
        "ts": "2026-12-14T00:00:00Z",
        "payload": {
            "deviceName": "mac",
            "os": "darwin",
            "connectorVersion": "1.0",
            "protocolVersion": "1.0",
            "tools": [
                {
                    "name": "echo",
                    "readOnly": True,
                    "requireApproval": False,
                    "fingerprint": "sha256:e",
                }
            ],
            "pendingRequestIds": pending or [],
        },
    }


def test_register_persists_device_and_tools():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)

    asyncio.run(gateway.on_message("t1", "dev1", register_message()))

    assert transport.sent[-1]["type"] == "register_ack"
    with factory() as db:
        assert repo.get_device(db, "t1", "dev1") is not None
        assert repo.get_tool(db, "t1", "dev1", "echo") is not None


def test_heartbeat_ack():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)

    asyncio.run(
        gateway.on_message(
            "t1", "dev1", {"type": "heartbeat", "payload": {"load": 0.1}}
        )
    )
    assert transport.sent[-1]["type"] == "heartbeat_ack"


def test_call_tool_roundtrip_and_invocation_recorded():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))

    async def scenario() -> dict:
        task = asyncio.create_task(
            gateway.call_tool("t1", "dev1", "echo", {"query": "hi"}, timeout=1)
        )
        await asyncio.sleep(0)
        call = [m for m in transport.sent if m["type"] == "tool_call"][-1]
        await gateway.on_message(
            "t1",
            "dev1",
            {
                "type": "tool_result",
                "requestId": call["requestId"],
                "payload": {"status": "ok", "summary": {"text": "echo: hi"}},
            },
        )
        return await task

    result = asyncio.run(scenario())
    assert result["status"] == "ok"
    with factory() as db:
        invocation = repo.get_invocation(db, "t1", result["requestId"])
        assert invocation is not None
        assert invocation.status == "ok"


def test_call_tool_enforces_execution_epoch():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))
    with factory() as db:
        execution = exec_repo.create_execution(
            db,
            "t1",
            "u1",
            ExecutionCreateRequest(prompt="device", device_id="dev1"),
            "epoch-1",
        )

    async def mismatch():
        try:
            await gateway.call_tool(
                "t1",
                "dev1",
                "echo",
                {"query": "hi"},
                execution_id=execution.id,
                epoch=2,
                timeout=1,
            )
        except RuntimeError as exc:
            return str(exc)
        return None

    assert "epoch" in asyncio.run(mismatch())


def test_register_resume_action_resend_result():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)

    with factory() as db:
        repo.create_invocation(db, "t1", "dev1", "echo", "req_done")
        repo.finish_invocation(db, "t1", "req_done", "ok")

    asyncio.run(
        gateway.on_message("t1", "dev1", register_message(pending=["req_done"]))
    )
    ack = transport.sent[-1]
    assert ack["type"] == "register_ack"
    assert ack["payload"]["resume"][0]["action"] == "resend_result"


def test_offline_gateway_queues_and_resends_after_register():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))
    gateway.detach("t1", "dev1")

    async def scenario() -> dict:
        task = asyncio.create_task(
            gateway.call_tool(
                "t1",
                "dev1",
                "echo",
                {"query": "hi"},
                timeout=2,
                idempotency_key="offline-1",
            )
        )
        await asyncio.sleep(0)
        assert not [m for m in transport.sent if m["type"] == "tool_call"]
        reconnected = FakeTransport()
        gateway.attach("t1", "dev1", reconnected)
        await gateway.on_message("t1", "dev1", register_message())
        calls = [m for m in reconnected.sent if m["type"] == "tool_call"]
        assert len(calls) == 1
        assert calls[0]["payload"]["idempotencyKey"] == "offline-1"
        await gateway.on_message(
            "t1",
            "dev1",
            {
                "type": "tool_result",
                "requestId": calls[0]["requestId"],
                "payload": {"status": "ok", "summary": {"text": "rec"}},
            },
        )
        return await task

    assert asyncio.run(scenario())["status"] == "ok"


def test_idempotency_key_returns_cached_and_survives_restart():
    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))

    async def first_call():
        task = asyncio.create_task(
            gateway.call_tool(
                "t1",
                "dev1",
                "echo",
                {"query": "hi"},
                timeout=1,
                idempotency_key="same-key",
            )
        )
        await asyncio.sleep(0)
        call = [m for m in transport.sent if m["type"] == "tool_call"][-1]
        await gateway.on_message(
            "t1",
            "dev1",
            {
                "type": "tool_result",
                "requestId": call["requestId"],
                "payload": {"status": "ok", "summary": {"text": "once"}},
            },
        )
        return await task

    result = asyncio.run(first_call())
    assert result["status"] == "ok"
    calls_before = len([m for m in transport.sent if m["type"] == "tool_call"])
    duplicate = asyncio.run(
        gateway.call_tool(
            "t1",
            "dev1",
            "echo",
            {"query": "hi"},
            timeout=1,
            idempotency_key="same-key",
        )
    )
    assert duplicate["deduped"] is True
    assert len([m for m in transport.sent if m["type"] == "tool_call"]) == calls_before

    restarted = DeviceGateway(db_factory=factory)
    restarted_transport = FakeTransport()
    restarted.attach("t1", "dev1", restarted_transport)
    asyncio.run(restarted.on_message("t1", "dev1", register_message()))
    cached = asyncio.run(
        restarted.call_tool(
            "t1",
            "dev1",
            "echo",
            {"query": "hi"},
            timeout=1,
            idempotency_key="same-key",
        )
    )
    assert cached["deduped"] is True
    assert not [m for m in restarted_transport.sent if m["type"] == "tool_call"]


def test_register_expires_stale_running_invocations():
    from datetime import timedelta

    from app.models import utcnow

    factory = make_factory()
    gateway = DeviceGateway(db_factory=factory)
    transport = FakeTransport()
    gateway.attach("t1", "dev1", transport)
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))
    with factory() as db:
        repo.create_invocation(
            db,
            "t1",
            "dev1",
            "echo",
            "req_stale",
            deadline_at=utcnow() - timedelta(seconds=1),
        )
    asyncio.run(gateway.on_message("t1", "dev1", register_message()))
    with factory() as db:
        invocation = repo.get_invocation(db, "t1", "req_stale")
        assert invocation.status == "timeout"
        assert invocation.error_json["code"] == "DEADLINE_EXCEEDED"
