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
    captured: dict = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        _FakeClient.captured["json"] = kwargs.get("json")
        return _FakeResponse()


def test_real_llm_path_parses_decision(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(llm.settings, "llm_api_key", "key")
    monkeypatch.setattr(llm.httpx, "AsyncClient", _FakeClient)

    result = asyncio.run(
        llm.call_llm(
            {
                "prompt": "hello",
                "model_settings": {"model": "m1", "temperature": 0.7},
            }
        )
    )
    assert result["done"] is True
    assert result["text"] == "ok"
    assert _FakeClient.captured["json"]["model"] == "m1"
    assert _FakeClient.captured["json"]["temperature"] == 0.7


class _NativeToolClient:
    captured: dict = {}

    def __init__(self, *args, **kwargs) -> None:
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, url, **kwargs):
        _NativeToolClient.captured["json"] = kwargs.get("json")

        class _Resp:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "choices": [
                        {
                            "message": {
                                "content": "",
                                "tool_calls": [
                                    {
                                        "id": "call_1",
                                        "type": "function",
                                        "function": {
                                            "name": "mcp__search",
                                            "arguments": '{"q":"hi"}',
                                        },
                                    }
                                ],
                            }
                        }
                    ],
                    "usage": {"total_tokens": 17},
                }

        return _Resp()


def test_native_tool_calls_and_history(monkeypatch):
    monkeypatch.setattr(llm.settings, "llm_base_url", "https://llm.example/v1")
    monkeypatch.setattr(llm.settings, "llm_api_key", "key")
    monkeypatch.setattr(llm.httpx, "AsyncClient", _NativeToolClient)

    tools = [
        {
            "type": "function",
            "function": {
                "name": "mcp__search",
                "description": "search",
                "parameters": {"type": "object", "properties": {}},
            },
        }
    ]
    history = [
        {"role": "user", "content": "find"},
        {"role": "assistant", "content": "calling"},
        {"role": "user", "content": "Tool result: {}"},
    ]
    result = asyncio.run(
        llm.call_llm({"prompt": "find", "history": history, "tools": tools})
    )
    assert result["native"] is True
    assert result["tool_call"]["tool"] == "mcp__search"
    assert result["tool_call"]["args"] == {"q": "hi"}
    assert result["usage_tokens"] == 17
    payload = _NativeToolClient.captured["json"]
    assert payload["tools"] == tools
    assert len(payload["messages"]) == 4
