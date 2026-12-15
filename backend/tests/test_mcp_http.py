import asyncio

from runtime.activities import mcp
from app.services import mcp_client


async def _fake_post(endpoint, payload, timeout=30):
    return {"result": {"content": [{"type": "text", "text": "ok"}]}}


def test_real_mcp_path_parses_result(monkeypatch):
    monkeypatch.setattr(mcp.settings, "mcp_endpoint", "https://mcp.example/mcp")
    monkeypatch.setattr(mcp_client, "post_json", _fake_post)

    result = asyncio.run(mcp.call_tool("echo", {"query": "x"}))
    assert result["ok"] is True
    assert result["content"][0]["text"] == "ok"
