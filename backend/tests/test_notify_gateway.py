import asyncio

import pytest
from fastapi.testclient import TestClient

from app.api.devices import gateway as global_gateway
from app.device.gateway import DeviceGateway
from device_gateway.app import app


class NotifyAckTransport:
    def __init__(self, gw, tenant="t1", device="dev1"):
        self.gw = gw
        self.tenant = tenant
        self.device = device
        self.sent = []

    async def send(self, message):
        self.sent.append(message)
        if message["type"] == "notify":
            asyncio.create_task(
                self.gw.on_message(
                    self.tenant,
                    self.device,
                    {
                        "type": "notify_ack",
                        "requestId": message["requestId"],
                        "payload": {"status": "accepted"},
                    },
                )
            )


class SilentTransport:
    def __init__(self):
        self.sent = []

    async def send(self, message):
        self.sent.append(message)


def test_gateway_notify_roundtrip():
    gw = DeviceGateway()
    transport = NotifyAckTransport(gw)
    gw.attach("t1", "dev1", transport)
    result = asyncio.run(
        gw.notify(
            "t1",
            "dev1",
            {"id": "n1", "title": "提醒", "body": "正文"},
            timeout=1,
        )
    )
    assert result["status"] == "accepted"
    notify = [m for m in transport.sent if m["type"] == "notify"][0]
    assert notify["payload"]["body"] == "正文"
    assert notify["requestId"] == result["requestId"]


def test_gateway_notify_offline_and_timeout():
    gw = DeviceGateway()
    with pytest.raises(RuntimeError):
        asyncio.run(gw.notify("t1", "dev-offline", {"body": "x"}, timeout=0.1))
    gw.attach("t1", "dev1", SilentTransport())
    with pytest.raises(RuntimeError):
        asyncio.run(gw.notify("t1", "dev1", {"body": "x"}, timeout=0.05))


def test_internal_notify_endpoint_routes_to_device():
    transport = NotifyAckTransport(global_gateway)
    global_gateway.attach("t1", "dev-api", transport)
    client = TestClient(app)
    resp = client.post(
        "/internal/notify",
        headers={"X-Internal-Token": "dev-internal"},
        json={
            "tenant_id": "t1",
            "device_id": "dev-api",
            "notification": {
                "id": "n1",
                "title": "提醒",
                "body": "正文",
                "priority": "normal",
            },
            "timeout_seconds": 1,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "accepted"
    sent = [m for m in transport.sent if m["type"] == "notify"]
    assert sent and sent[-1]["payload"]["title"] == "提醒"


def test_internal_notify_endpoint_auth_and_offline():
    client = TestClient(app)
    resp = client.post(
        "/internal/notify",
        headers={"X-Internal-Token": "wrong"},
        json={"tenant_id": "t1", "device_id": "x", "notification": {"body": "x"}},
    )
    assert resp.status_code == 401
    offline = client.post(
        "/internal/notify",
        headers={"X-Internal-Token": "dev-internal"},
        json={
            "tenant_id": "t1",
            "device_id": "missing-device",
            "notification": {"body": "x"},
        },
    )
    assert offline.status_code == 409
