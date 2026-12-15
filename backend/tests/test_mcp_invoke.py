import asyncio

from app.services import mcp_invoke


async def _fake_post(endpoint, payload, timeout=30):
    return {"result": {"content": [{"type": "text", "text": "ok"}]}}


def test_invoke_tool_parses_result(monkeypatch):
    monkeypatch.setattr(mcp_invoke.mcp_client, "post_json", _fake_post)
    result = asyncio.run(
        mcp_invoke.invoke_tool("https://mcp.example/mcp", "echo", {"q": 1})
    )
    assert result["ok"] is True
    assert result["content"][0]["text"] == "ok"
