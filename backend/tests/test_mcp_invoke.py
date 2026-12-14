import asyncio

from app.services import mcp_invoke


class _FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {"result": {"content": [{"type": "text", "text": "ok"}]}}


class _FakeClient:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        return _FakeResponse()


def test_invoke_tool_parses_result(monkeypatch):
    monkeypatch.setattr(mcp_invoke.httpx, "AsyncClient", _FakeClient)
    result = asyncio.run(
        mcp_invoke.invoke_tool("https://mcp.example/mcp", "echo", {"q": 1})
    )
    assert result["ok"] is True
    assert result["content"][0]["text"] == "ok"
