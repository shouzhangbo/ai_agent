import asyncio

from runtime.activities import mcp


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


def test_real_mcp_path_parses_result(monkeypatch):
    monkeypatch.setattr(mcp.settings, "mcp_endpoint", "https://mcp.example/mcp")
    monkeypatch.setattr(mcp.httpx, "AsyncClient", _FakeClient)

    result = asyncio.run(mcp.call_tool("echo", {"query": "x"}))
    assert result["ok"] is True
    assert result["content"][0]["text"] == "ok"
