from typing import Any

import httpx

from app.config import settings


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


async def call_tool(tool: str, args: dict[str, Any]) -> dict[str, Any]:
    if not settings.mcp_endpoint:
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
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(settings.mcp_endpoint, json=payload)
        resp.raise_for_status()
        return parse_tool_result(resp.json())
