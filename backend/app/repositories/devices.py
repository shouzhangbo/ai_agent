from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Device, DeviceTool, LocalInvocation, utcnow


def upsert_device(
    db: Session,
    tenant_id: str,
    device_id: str,
    name: str | None = None,
    os_name: str | None = None,
    connector_version: str | None = None,
    status: str = "online",
) -> Device:
    device = db.scalar(
        select(Device).where(Device.tenant_id == tenant_id, Device.id == device_id)
    )
    if device is None:
        device = Device(id=device_id, tenant_id=tenant_id, created_at=utcnow())
        db.add(device)
    device.name = name or device.name
    device.os = os_name or device.os
    device.connector_version = connector_version or device.connector_version
    device.status = status
    device.last_seen_at = utcnow()
    db.commit()
    db.refresh(device)
    return device


def upsert_tools(
    db: Session, tenant_id: str, device_id: str, tools: list[dict[str, Any]]
) -> None:
    now = utcnow()
    for item in tools:
        name = item.get("name")
        if not name:
            continue
        tool = db.scalar(
            select(DeviceTool).where(
                DeviceTool.tenant_id == tenant_id,
                DeviceTool.device_id == device_id,
                DeviceTool.tool_name == name,
            )
        )
        if tool is None:
            tool = DeviceTool(
                tenant_id=tenant_id, device_id=device_id, tool_name=name
            )
            db.add(tool)
        tool.read_only = bool(item.get("readOnly", True))
        tool.require_approval = bool(item.get("requireApproval", False))
        tool.fingerprint = str(item.get("fingerprint", ""))
        tool.schema_hash = item.get("schemaHash")
        tool.enabled = True
        tool.last_seen_at = now
    db.commit()


def touch_device(db: Session, tenant_id: str, device_id: str) -> None:
    device = db.scalar(
        select(Device).where(Device.tenant_id == tenant_id, Device.id == device_id)
    )
    if device is not None:
        device.status = "online"
        device.last_seen_at = utcnow()
        db.commit()


def get_device(db: Session, tenant_id: str, device_id: str) -> Device | None:
    return db.scalar(
        select(Device).where(Device.tenant_id == tenant_id, Device.id == device_id)
    )


def get_tool(
    db: Session, tenant_id: str, device_id: str, tool_name: str
) -> DeviceTool | None:
    return db.scalar(
        select(DeviceTool).where(
            DeviceTool.tenant_id == tenant_id,
            DeviceTool.device_id == device_id,
            DeviceTool.tool_name == tool_name,
            DeviceTool.enabled.is_(True),
        )
    )


def list_devices(db: Session, tenant_id: str, limit: int = 100) -> list[Device]:
    return list(
        db.scalars(
            select(Device)
            .where(Device.tenant_id == tenant_id)
            .order_by(Device.created_at.desc())
            .limit(limit)
        )
    )


def list_tools(db: Session, tenant_id: str, device_id: str) -> list[DeviceTool]:
    return list(
        db.scalars(
            select(DeviceTool).where(
                DeviceTool.tenant_id == tenant_id,
                DeviceTool.device_id == device_id,
            )
        )
    )


def create_invocation(
    db: Session,
    tenant_id: str,
    device_id: str,
    tool_name: str,
    request_id: str,
    input_hash: str | None = None,
    execution_id: str | None = None,
    step_id: str | None = None,
    deadline_at: datetime | None = None,
) -> LocalInvocation:
    invocation = LocalInvocation(
        id=request_id,
        tenant_id=tenant_id,
        execution_id=execution_id,
        step_id=step_id,
        device_id=device_id,
        tool_name=tool_name,
        request_id=request_id,
        status="running",
        input_hash=input_hash,
        attempt=1,
        deadline_at=deadline_at,
        created_at=utcnow(),
    )
    db.add(invocation)
    db.commit()
    db.refresh(invocation)
    return invocation


def list_invocations(
    db: Session, tenant_id: str, device_id: str, limit: int = 100
) -> list[LocalInvocation]:
    return list(
        db.scalars(
            select(LocalInvocation)
            .where(
                LocalInvocation.tenant_id == tenant_id,
                LocalInvocation.device_id == device_id,
            )
            .order_by(LocalInvocation.created_at.desc())
            .limit(limit)
        )
    )


def expire_stale_invocations(db: Session, tenant_id: str, device_id: str) -> int:
    rows = list(
        db.scalars(
            select(LocalInvocation).where(
                LocalInvocation.tenant_id == tenant_id,
                LocalInvocation.device_id == device_id,
                LocalInvocation.status == "running",
                LocalInvocation.deadline_at.is_not(None),
                LocalInvocation.deadline_at < utcnow(),
            )
        )
    )
    for row in rows:
        row.status = "timeout"
        row.error_json = {"code": "DEADLINE_EXCEEDED", "retryable": True}
    if rows:
        db.commit()
    return len(rows)


def get_invocation(
    db: Session, tenant_id: str, request_id: str
) -> LocalInvocation | None:
    return db.scalar(
        select(LocalInvocation).where(
            LocalInvocation.tenant_id == tenant_id,
            LocalInvocation.request_id == request_id,
        )
    )


def finish_invocation(
    db: Session,
    tenant_id: str,
    request_id: str,
    status: str,
    output_summary: dict | None = None,
    artifact_ref: str | None = None,
    error: dict | None = None,
) -> LocalInvocation | None:
    invocation = get_invocation(db, tenant_id, request_id)
    if invocation is None:
        return None
    invocation.status = status
    invocation.output_summary = output_summary
    invocation.artifact_ref = artifact_ref
    invocation.error_json = error
    db.commit()
    return invocation
