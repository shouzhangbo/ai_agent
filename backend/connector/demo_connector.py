"""Reference Local Connector (P2-W8 skeleton).

Usage:
  python -m connector.demo_connector \
    --url ws://localhost:8000/v1/devices/connect?token=dev:tenant-1:dev-1

Implements: outbound wss, register, heartbeat, tool_call handling, result outbox.
Only the `echo` tool is supported in this skeleton.
"""
import argparse
import asyncio
import json
import uuid
from typing import Any

import websockets

TOOLS = [
    {
        "name": "echo",
        "readOnly": True,
        "requireApproval": False,
        "fingerprint": "sha256:echo",
    }
]


def envelope(type_: str, payload: dict[str, Any], *, request_id: str | None = None) -> dict:
    return {
        "schemaVersion": 1,
        "protocolVersion": "1.0",
        "type": type_,
        "messageId": f"msg_{uuid.uuid4().hex[:12]}",
        "requestId": request_id,
        "executionId": None,
        "deviceId": None,
        "epoch": None,
        "traceId": uuid.uuid4().hex,
        "ts": "2026-12-14T00:00:00Z",
        "payload": payload,
    }


class Connector:
    def __init__(self, url: str, heartbeat_sec: float = 15.0) -> None:
        self.url = url
        self.heartbeat_sec = heartbeat_sec
        self.outbox: dict[str, dict] = {}
        self.pending: set[str] = set()

    async def _send(self, ws, message: dict) -> None:
        await ws.send(json.dumps(message))

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(self.heartbeat_sec)
            await self._send(
                ws,
                envelope("heartbeat", {"activeRequestIds": sorted(self.pending)}),
            )

    async def _handle_tool_call(self, ws, message: dict) -> None:
        request_id = message.get("requestId")
        payload = message.get("payload") or {}
        tool = payload.get("tool")
        args = payload.get("args") or {}
        self.pending.add(request_id)

        if tool == "echo":
            result = {
                "status": "ok",
                "summary": {"text": f"echo: {args.get('query', '')}"},
                "truncated": False,
            }
        else:
            result = {
                "status": "denied",
                "error": {"code": "TOOL_NOT_ALLOWED", "message": tool, "retryable": False},
            }

        reply = envelope("tool_result", result, request_id=request_id)
        self.outbox[request_id] = reply
        await self._send(ws, reply)
        self.outbox.pop(request_id, None)
        self.pending.discard(request_id)

    async def _handle_register_ack(self, ws, message: dict) -> None:
        for item in (message.get("payload") or {}).get("resume") or []:
            request_id = item.get("requestId")
            if item.get("action") == "resend_result" and request_id in self.outbox:
                await self._send(ws, self.outbox[request_id])

    async def run_forever(self) -> None:
        while True:
            try:
                async with websockets.connect(self.url) as ws:
                    await self._send(
                        ws,
                        envelope(
                            "register",
                            {
                                "deviceName": "demo-connector",
                                "os": "darwin",
                                "connectorVersion": "1.0.0",
                                "protocolVersion": "1.0",
                                "tools": TOOLS,
                                "pendingRequestIds": sorted(self.outbox),
                            },
                        ),
                    )
                    hb = asyncio.create_task(self._heartbeat(ws))
                    try:
                        async for raw in ws:
                            message = json.loads(raw)
                            if message.get("type") == "tool_call":
                                await self._handle_tool_call(ws, message)
                            elif message.get("type") == "register_ack":
                                await self._handle_register_ack(ws, message)
                    finally:
                        hb.cancel()
            except Exception as exc:  # noqa: BLE001
                print(f"connector disconnected: {exc}; retrying in 2s")
                await asyncio.sleep(2)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url",
        default="ws://localhost:8000/v1/devices/connect?token=dev:tenant-1:dev-1",
    )
    parser.add_argument("--heartbeat", type=float, default=15.0)
    args = parser.parse_args()
    asyncio.run(Connector(args.url, args.heartbeat).run_forever())


if __name__ == "__main__":
    main()
