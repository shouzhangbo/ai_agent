import asyncio
import json
import shlex
from typing import Any

from app.config import settings
from app.services import mcp_client


def parse_tool_result(data: dict[str, Any]) -> dict[str, Any]:
    if "error" in data and data["error"]:
        return {"ok": False, "error": data["error"]}
    result = data.get("result", data)
    is_error = bool(result.get("isError")) if isinstance(result, dict) else False
    if not isinstance(result, dict):
        result = {"content": result}
    return {
        "ok": not is_error,
        "content": result.get("content", []),
        "structuredContent": result.get("structuredContent"),
        "isError": is_error,
    }


async def _stdio_exchange(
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


async def _call_stdio(
    command: str, tool: str, args: dict[str, Any], timeout: float
) -> dict[str, Any]:
    if not settings.mcp_allow_stdio:
        raise RuntimeError("stdio transport disabled")
    proc = await asyncio.create_subprocess_exec(
        *shlex.split(command),
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        await _stdio_exchange(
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
        data = await _stdio_exchange(
            proc,
            {
                "jsonrpc": "2.0",
                "id": "1",
                "method": "tools/call",
                "params": {"name": tool, "arguments": args},
            },
            timeout,
        )
        return parse_tool_result(data)
    finally:
        proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2)
        except asyncio.TimeoutError:
            proc.kill()


async def call_tool(
    tool: str,
    args: dict[str, Any],
    endpoint: str | None = None,
    transport: str = "streamable_http",
) -> dict[str, Any]:
    if transport == "stdio" and endpoint:
        return await _call_stdio(endpoint, tool, args, 60)
    target = endpoint or settings.mcp_endpoint
    if not target:
        return {
            "ok": True,
            "content": [{"type": "text", "text": f"echo: {args.get('query', '')}"}],
            "meta": {"tool": tool, "stub": True},
        }

    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    data = await mcp_client.post_json(target, payload, timeout=60)
    return parse_tool_result(data)