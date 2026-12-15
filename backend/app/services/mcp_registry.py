import asyncio
import hashlib
import json
import shlex
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import McpServer, McpTool, utcnow
from app.services import mcp_client


def derive_risk(tool: dict[str, Any]) -> str:
    annotations = tool.get("annotations") or {}
    if annotations.get("destructiveHint"):
        return "high"
    if annotations.get("readOnlyHint") or annotations.get("idempotentHint"):
        return "low"
    return "medium"


def tool_fingerprint(tool: dict[str, Any]) -> str:
    payload = {
        "name": tool.get("name"),
        "description": tool.get("description"),
        "inputSchema": tool.get("inputSchema"),
        "annotations": tool.get("annotations"),
    }
    return hashlib.sha256(
        json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    ).hexdigest()


def _normalize_tools(raw: list[dict[str, Any]]) -> list[dict[str, Any]]:
    tools = []
    for item in raw:
        if not isinstance(item, dict) or not item.get("name"):
            continue
        tools.append(
            {
                "name": str(item["name"]),
                "description": str(item.get("description") or ""),
                "inputSchema": item.get("inputSchema"),
                "outputSchema": item.get("outputSchema"),
                "annotations": item.get("annotations") or {},
            }
        )
    return tools


async def list_tools_http(server: McpServer, timeout: float) -> list[dict[str, Any]]:
    data = await mcp_client.post_json(
        server.endpoint,
        {"jsonrpc": "2.0", "id": "discover", "method": "tools/list", "params": {}},
        timeout=timeout,
    )
    if data.get("error"):
        raise RuntimeError(str(data["error"]))
    result = data.get("result") or {}
    return _normalize_tools(result.get("tools") or [])


async def _stdio_request(
    proc: asyncio.subprocess.Process, payload: dict[str, Any], timeout: float
) -> dict[str, Any]:
    assert proc.stdin is not None and proc.stdout is not None
    proc.stdin.write((json.dumps(payload) + "\n").encode("utf-8"))
    await proc.stdin.drain()
    while True:
        line = await asyncio.wait_for(proc.stdout.readline(), timeout=timeout)
        if not line:
            raise RuntimeError("stdio server closed")
        try:
            data = json.loads(line.decode("utf-8"))
        except json.JSONDecodeError:
            continue
        if data.get("id") == payload.get("id"):
            return data


async def list_tools_stdio(server: McpServer, timeout: float) -> list[dict[str, Any]]:
    if not settings.mcp_allow_stdio:
        raise RuntimeError("stdio transport disabled")
    command = shlex.split(server.endpoint)
    if not command:
        raise RuntimeError("empty stdio command")
    proc = await asyncio.create_subprocess_exec(
        *command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        await _stdio_request(
            proc,
            {
                "jsonrpc": "2.0",
                "id": "init",
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {},
                    "clientInfo": {"name": "ai-agent-cloud", "version": "0.1.0"},
                },
            },
            timeout,
        )
        data = await _stdio_request(
            proc,
            {"jsonrpc": "2.0", "id": "discover", "method": "tools/list", "params": {}},
            timeout,
        )
        result = data.get("result") or {}
        return _normalize_tools(result.get("tools") or [])
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2)
        except asyncio.TimeoutError:
            proc.kill()


async def discover_tools(server: McpServer) -> list[dict[str, Any]]:
    timeout = settings.mcp_discovery_timeout_seconds
    if server.transport == "stdio":
        return await list_tools_stdio(server, timeout)
    return await list_tools_http(server, timeout)


def upsert_discovered(
    db: Session, tenant_id: str, server: McpServer, tools: list[dict[str, Any]]
) -> dict[str, int]:
    added = updated = drifted = 0
    drift_names: list[str] = []
    for item in tools:
        name = item["name"]
        fingerprint = tool_fingerprint(item)
        existing = db.scalar(
            select(McpTool).where(
                McpTool.server_id == server.id, McpTool.tool_name == name
            )
        )
        if existing is None:
            db.add(
                McpTool(
                    server_id=server.id,
                    tool_name=name,
                    namespaced_name=f"{server.name}.{name}",
                    input_schema=item.get("inputSchema"),
                    output_schema=item.get("outputSchema"),
                    risk_level=derive_risk(item),
                    fingerprint=fingerprint,
                    enabled=True,
                    last_seen_at=utcnow(),
                )
            )
            added += 1
            continue
        if existing.fingerprint != fingerprint:
            drifted += 1
            drift_names.append(name)
        existing.namespaced_name = f"{server.name}.{name}"
        existing.input_schema = item.get("inputSchema")
        existing.output_schema = item.get("outputSchema")
        existing.risk_level = derive_risk(item)
        existing.fingerprint = fingerprint
        existing.last_seen_at = utcnow()
        updated += 1

    server.health = "healthy"
    capabilities = dict(server.capabilities_json or {})
    capabilities["toolCount"] = len(tools)
    capabilities["lastDiscoveredAt"] = utcnow().isoformat()
    capabilities["drift"] = drift_names
    server.capabilities_json = capabilities
    db.commit()
    return {"added": added, "updated": updated, "drifted": drifted}


async def discover_and_upsert(
    db: Session, tenant_id: str, server: McpServer
) -> dict[str, int]:
    try:
        tools = await discover_tools(server)
    except Exception as exc:  # noqa: BLE001
        server.health = "unhealthy"
        capabilities = dict(server.capabilities_json or {})
        capabilities["lastError"] = str(exc)[:500]
        server.capabilities_json = capabilities
        db.commit()
        raise
    return upsert_discovered(db, tenant_id, server, tools)
