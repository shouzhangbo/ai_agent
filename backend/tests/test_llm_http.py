import asyncio

from runtime.activities import llm


class _FakeResponse:
    def raise_for_status(self) -> None:
        return None

    def json(self) -> dict:
        return {
            "choices": [{"message": {"content": '{"action":"done","answer":"ok"}'}}]
        }


class _FakeClient:
    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, *args, **kwargs):
        return _FakeResponse()


def test_real_llm_path_parses_decision(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(llm.settings, "llm_api_key", "key")
    monkeypatch.setattr(llm.httpx, "AsyncClient", _FakeClient)

    result = asyncio.run(llm.call_llm({"prompt": "hello"}))
    assert result["done"] is True
    assert result["text"] == "ok"
