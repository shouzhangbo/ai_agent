import asyncio

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401
from app.api.devices import gateway
from app.db import Base
from device_gateway.app import app


def make_factory():
    engine = create_engine(
        "sqlite://",
        poolclass=StaticPool,
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine, expire_on_commit=False)


class AutoTransport:
    """Responds to tool_call automatically, simulating a local connector."""

    def __init__(self, gw, tenant: str, device: str) -> None:
        self.gw = gw
        self.tenant = tenant
        self.device = device

    async def send(self, message: dict) -> None:
        if message["type"] == "tool_call":
            asyncio.create_task(
                self.gw.on_message(
                    self.tenant,
                    self.device,
                    {
                        "type": "tool_result",
                        "requestId": message["requestId"],
                        "payload": {"status": "ok", "summary": {"text": "echo"}},
                    },
                )
            )


def register_payload():
    return {
        "type": "register",
        "traceId": "t1",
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
        },
    }


def test_internal_call_routes_to_device():
    factory = make_factory()
    gateway._db_factory = factory
    gateway.attach("t1", "dev1", AutoTransport(gateway, "t1", "dev1"))
    asyncio.run(gateway.on_message("t1", "dev1", register_payload()))

    client = TestClient(app)
    resp = client.post(
        "/internal/tools/call",
        headers={"X-Internal-Token": "dev-internal"},
        json={
            "tenant_id": "t1",
            "device_id": "dev1",
            "tool": "echo",
            "args": {"query": "hi"},
            "timeout_seconds": 2,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"


def test_internal_call_rejects_bad_token():
    client = TestClient(app)
    resp = client.post(
        "/internal/tools/call",
        headers={"X-Internal-Token": "wrong"},
        json={"tenant_id": "t1", "device_id": "dev1", "tool": "echo"},
    )
    assert resp.status_code == 401
