from runtime.activities.mcp import parse_tool_result


def test_parse_ok_result():
    out = parse_tool_result({"result": {"content": [{"type": "text", "text": "x"}]}})
    assert out["ok"] is True
    assert out["content"][0]["text"] == "x"


def test_parse_rpc_error():
    out = parse_tool_result({"error": {"code": -32601, "message": "no method"}})
    assert out["ok"] is False


def test_parse_is_error():
    out = parse_tool_result({"result": {"isError": True, "content": []}})
    assert out["ok"] is False
