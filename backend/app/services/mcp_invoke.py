from typing import Any

from app.services import mcp_client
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
    data = await mcp_client.post_json(endpoint, payload, timeout=timeout)
    return parse_tool_result(data)
