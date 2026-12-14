from typing import Any

import httpx

from runtime.activities.mcp import parse_tool_result


async def invoke_tool(
    endpoint: str, tool_name: str, args: dict[str, Any], timeout: float = 30
) -> dict[str, Any]:
    payload = {
        "jsonrpc": "2.0",
        "id": "1",
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": args},
    }
    async with httpx.AsyncClient(timeout=timeout) as client:
        resp = await client.post(endpoint, json=payload)
        resp.raise_for_status()
        return parse_tool_result(resp.json())
