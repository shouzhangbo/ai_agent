import json
from typing import Any

import httpx

from app.config import settings

SYSTEM_PROMPT = """You are an agent inside a durable workflow.
Decide the next action and reply with JSON ONLY, one of:
{"action":"tool","tool":"<name>","args":{...}}
{"action":"done","answer":"<final answer>"}
Available tools: echo.
If a tool result is provided, decide whether you are done."""


def _extract_json(text: str) -> dict | None:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`").strip()
        if text.lower().startswith("json"):
            text = text[4:].strip()
    try:
        value = json.loads(text)
        return value if isinstance(value, dict) else None
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start >= 0 and end > start:
            try:
                value = json.loads(text[start : end + 1])
                return value if isinstance(value, dict) else None
            except json.JSONDecodeError:
                return None
        return None


def parse_decision(text: str) -> dict[str, Any]:
    data = _extract_json(text)
    if data is None:
        return {"done": True, "text": text}
    if data.get("action") == "tool":
        return {
            "text": data.get("text", ""),
            "tool_call": {
                "tool": data.get("tool"),
                "args": data.get("args") or {},
            },
        }
    return {"done": True, "text": data.get("answer") or data.get("text") or ""}


def _stub(req: dict[str, Any]) -> dict[str, Any]:
    if not req.get("has_tool_result"):
        return {
            "text": "calling tool",
            "tool_call": {"tool": "echo", "args": {"query": req.get("prompt", "")}},
        }
    return {"done": True, "text": f"done: {req.get('tool_result')}"}


async def call_llm(req: dict[str, Any]) -> dict[str, Any]:
    if not (settings.llm_base_url and settings.llm_api_key):
        return _stub(req)

    system_prompt = req.get("system") or SYSTEM_PROMPT
    context_blocks = req.get("context_blocks") or []
    if context_blocks:
        system_prompt = system_prompt + "\n\n" + "\n\n".join(context_blocks)
    messages = [{"role": "system", "content": system_prompt}]
    if req.get("has_tool_result"):
        messages.append(
            {
                "role": "user",
                "content": "Tool result: "
                + json.dumps(req.get("tool_result"), ensure_ascii=False),
            }
        )
    messages.append({"role": "user", "content": req.get("prompt", "")})

    model_settings = req.get("model_settings") or {}
    model = model_settings.get("model") or settings.llm_model
    temperature = model_settings.get("temperature", 0)

    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json={"model": model, "messages": messages, "temperature": temperature},
        )
        resp.raise_for_status()
        data = resp.json()

    text = data["choices"][0]["message"].get("content") or ""
    return parse_decision(text)
