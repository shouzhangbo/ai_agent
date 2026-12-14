from runtime.activities.llm import parse_decision


def test_parse_tool_decision():
    out = parse_decision('{"action":"tool","tool":"echo","args":{"q":1}}')
    assert out["tool_call"]["tool"] == "echo"
    assert out["tool_call"]["args"] == {"q": 1}


def test_parse_done_with_code_fence():
    out = parse_decision('```json\n{"action":"done","answer":"ok"}\n```')
    assert out["done"] is True
    assert out["text"] == "ok"


def test_parse_plain_text_falls_back_to_done():
    out = parse_decision("just some text")
    assert out["done"] is True
    assert out["text"] == "just some text"
