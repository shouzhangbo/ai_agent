import asyncio
import hashlib
import json
import uuid
from datetime import timedelta
from typing import Any, Protocol

from app.config import settings
from app.db import SessionLocal
from app.models import Execution, utcnow
from app.repositories import assistant as assistant_repo
from app.repositories import devices as device_repo

PROTOCOL_VERSION = "1.0"


class Transport(Protocol):
    async def send(self, message: dict[str, Any]) -> None: ...


def make_envelope(
    type_: str,
    payload: dict[str, Any],
    *,
    device_id: str | None = None,
    request_id: str | None = None,
    execution_id: str | None = None,
    epoch: int | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    return {
        "schemaVersion": 1,
        "protocolVersion": PROTOCOL_VERSION,
        "type": type_,
        "messageId": f"msg_{uuid.uuid4().hex[:12]}",
        "requestId": request_id,
        "executionId": execution_id,
        "deviceId": device_id,
        "epoch": epoch,
        "traceId": trace_id or uuid.uuid4().hex,
        "ts": utcnow().isoformat() + "Z",
        "payload": payload,
    }


class DeviceGateway:
    def __init__(self, db_factory=SessionLocal) -> None:
        self._db_factory = db_factory
        self._transports: dict[tuple[str, str], Transport] = {}
        self._pending: dict[str, tuple[str, asyncio.Future]] = {}

    def attach(self, tenant_id: str, device_id: str, transport: Transport) -> None:
        self._transports[(tenant_id, device_id)] = transport

    def detach(self, tenant_id: str, device_id: str) -> None:
        self._transports.pop((tenant_id, device_id), None)
        for request_id, (dev, future) in list(self._pending.items()):
            if dev == device_id and not future.done():
                future.set_exception(RuntimeError("device disconnected"))
                self._pending.pop(request_id, None)

    async def _send(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        transport = self._transports.get((tenant_id, device_id))
        if transport is not None:
            await transport.send(message)

    async def on_message(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        type_ = message.get("type")
        if type_ == "register":
            await self._on_register(tenant_id, device_id, message)
        elif type_ == "heartbeat":
            await self._on_heartbeat(tenant_id, device_id, message)
        elif type_ == "tool_result":
            await self._on_tool_result(tenant_id, device_id, message)
        elif type_ == "event":
            await self._on_device_event(tenant_id, device_id, message)
        elif type_ == "cancel_ack":
            return
        elif type_ == "error":
            await self._on_error(tenant_id, device_id, message)
        else:
            await self._send(
                tenant_id,
                device_id,
                make_envelope(
                    "error",
                    {
                        "code": "PROTOCOL_UNKNOWN_TYPE",
                        "message": f"unknown message type: {type_}",
                        "retryable": False,
                    },
                    device_id=device_id,
                    request_id=message.get("requestId"),
                    trace_id=message.get("traceId"),
                ),
            )

    async def _on_register(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        payload = message.get("payload") or {}
        with self._db_factory() as db:
            device_repo.upsert_device(
                db,
                tenant_id,
                device_id,
                name=payload.get("deviceName"),
                os_name=payload.get("os"),
                connector_version=payload.get("connectorVersion"),
            )
            device_repo.upsert_tools(
                db, tenant_id, device_id, payload.get("tools") or []
            )
            resume = []
            for request_id in payload.get("pendingRequestIds") or []:
                invocation = device_repo.get_invocation(db, tenant_id, request_id)
                if invocation is None:
                    action = "retry_call"
                elif invocation.status in {
                    "ok",
                    "error",
                    "denied",
                    "timeout",
                    "cancelled",
                }:
                    action = "resend_result"
                else:
                    action = "retry_call"
                resume.append({"requestId": request_id, "action": action})

        ack = make_envelope(
            "register_ack",
            {
                "deviceId": device_id,
                "agreedProtocolVersion": PROTOCOL_VERSION,
                "policy": {
                    "approvalMode": "local",
                    "maxPayloadBytes": 4194304,
                    "heartbeatSec": 15,
                },
                "serverTime": utcnow().isoformat() + "Z",
                "resume": resume,
            },
            device_id=device_id,
            trace_id=message.get("traceId"),
        )
        await self._send(tenant_id, device_id, ack)

    async def _on_heartbeat(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        with self._db_factory() as db:
            device_repo.touch_device(db, tenant_id, device_id)
        await self._send(
            tenant_id,
            device_id,
            make_envelope(
                "heartbeat_ack",
                {"serverTime": utcnow().isoformat() + "Z"},
                device_id=device_id,
                trace_id=message.get("traceId"),
            ),
        )

    async def _on_tool_result(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        request_id = message.get("requestId")
        if not request_id:
            return
        payload = message.get("payload") or {}
        with self._db_factory() as db:
            device_repo.finish_invocation(
                db,
                tenant_id,
                request_id,
                payload.get("status", "error"),
                output_summary=payload.get("summary"),
                artifact_ref=payload.get("artifactRef"),
                error=payload.get("error"),
            )
        pending = self._pending.get(request_id)
        if pending is not None:
            _, future = pending
            self._pending.pop(request_id, None)
            if not future.done():
                future.set_result({"requestId": request_id, **payload})

    async def _on_device_event(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        payload = message.get("payload") or {}
        client_event_id = payload.get("clientEventId") or message.get("messageId")
        if not client_event_id:
            return
        event_type = payload.get("eventType") or "device_event"
        with self._db_factory() as db:
            assistant_repo.ingest_event(
                db,
                tenant_id,
                f"device:{device_id}",
                str(client_event_id),
                event_type,
                payload.get("payload") or {},
            )

    async def _on_error(
        self, tenant_id: str, device_id: str, message: dict[str, Any]
    ) -> None:
        request_id = message.get("requestId")
        if not request_id:
            return
        pending = self._pending.get(request_id)
        if pending is not None:
            _, future = pending
            self._pending.pop(request_id, None)
            if not future.done():
                future.set_exception(
                    RuntimeError((message.get("payload") or {}).get("message", "error"))
                )

    async def call_tool(
        self,
        tenant_id: str,
        device_id: str,
        tool: str,
        args: dict[str, Any],
        execution_id: str | None = None,
        step_id: str | None = None,
        timeout: float | None = None,
        epoch: int | None = None,
    ) -> dict[str, Any]:
        if (tenant_id, device_id) not in self._transports:
            raise RuntimeError("device offline")
        timeout = timeout or settings.device_tool_timeout_seconds
        with self._db_factory() as db:
            if execution_id:
                execution = db.get(Execution, execution_id)
                if execution is not None:
                    if execution.tenant_id != tenant_id:
                        raise RuntimeError("execution tenant mismatch")
                    if execution.host_device_id and execution.host_device_id != device_id:
                        raise RuntimeError("execution bound to another device")
                    if epoch is None:
                        raise RuntimeError("execution epoch required")
                    if int(epoch) != int(execution.host_epoch):
                        raise RuntimeError("stale execution epoch")
            tool_row = device_repo.get_tool(db, tenant_id, device_id, tool)
            if tool_row is None:
                raise RuntimeError("tool not allowed")
            fingerprint = tool_row.fingerprint
            request_id = f"req_{uuid.uuid4().hex[:16]}"
            input_hash = hashlib.sha256(
                json.dumps(args, sort_keys=True).encode("utf-8")
            ).hexdigest()
            device_repo.create_invocation(
                db,
                tenant_id,
                device_id,
                tool,
                request_id,
                input_hash=input_hash,
                execution_id=execution_id,
                step_id=step_id,
                deadline_at=utcnow() + timedelta(seconds=timeout),
            )

        future = asyncio.get_running_loop().create_future()
        self._pending[request_id] = (device_id, future)
        await self._send(
            tenant_id,
            device_id,
            make_envelope(
                "tool_call",
                {
                    "tool": tool,
                    "toolFingerprint": fingerprint,
                    "args": args,
                    "deadlineMs": int(timeout * 1000),
                    "idempotencyKey": f"{execution_id or 'adhoc'}:{request_id}",
                },
                device_id=device_id,
                request_id=request_id,
                execution_id=execution_id,
                epoch=epoch,
            ),
        )
        try:
            return await asyncio.wait_for(future, timeout=timeout)
        except asyncio.TimeoutError:
            with self._db_factory() as db:
                device_repo.finish_invocation(
                    db,
                    tenant_id,
                    request_id,
                    "timeout",
                    error={"code": "DEADLINE_EXCEEDED", "retryable": True},
                )
            raise
        finally:
            self._pending.pop(request_id, None)
