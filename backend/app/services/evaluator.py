import json
from typing import Any

import httpx

from app.config import settings

EVALUATE_SYSTEM = """You are an evaluator inside an agent runtime.
Given task results and acceptance criteria, reply with JSON ONLY:
{"ok": true|false, "score": 0..1, "gaps": ["task_key"], "reasons": ["..."]}
Judge only from supplied results and criteria."""


def evaluate_results(
    results: dict[str, Any], acceptance: list[str] | None = None
) -> dict[str, Any]:
    gaps = [
        key
        for key, value in results.items()
        if not (isinstance(value, dict) and value.get("result"))
    ]
    checked = len(results)
    score = 0.0 if checked == 0 else round((checked - len(gaps)) / checked, 3)
    return {
        "ok": not gaps and checked > 0,
        "score": score,
        "checked": checked,
        "gaps": gaps,
        "acceptance": acceptance or [],
    }


def merge_model_evaluation(
    deterministic: dict[str, Any], model: dict[str, Any]
) -> dict[str, Any]:
    gaps = sorted(
        set(deterministic.get("gaps") or []) | set(model.get("gaps") or [])
    )
    try:
        model_score = float(model.get("score", deterministic.get("score", 0.0)))
    except (TypeError, ValueError):
        model_score = float(deterministic.get("score", 0.0))
    model_score = max(0.0, min(1.0, model_score))
    return {
        **deterministic,
        "gaps": gaps,
        "ok": bool(deterministic.get("ok")) and bool(model.get("ok")) and not gaps,
        "score": round(min(float(deterministic.get("score", 0.0)), model_score), 3),
        "model": {
            "score": model_score,
            "reasons": model.get("reasons") or [],
        },
    }


async def evaluate_with_model(
    results: dict[str, Any], acceptance: list[str] | None = None
) -> dict[str, Any] | None:
    if not (settings.llm_base_url and settings.llm_api_key):
        return None
    payload = {
        "model": settings.llm_model,
        "temperature": 0,
        "messages": [
            {"role": "system", "content": EVALUATE_SYSTEM},
            {
                "role": "user",
                "content": json.dumps(
                    {"results": results, "acceptance": acceptance or []},
                    ensure_ascii=False,
                    default=str,
                ),
            },
        ],
    }
    async with httpx.AsyncClient(timeout=60) as client:
        resp = await client.post(
            f"{settings.llm_base_url.rstrip('/')}/chat/completions",
            headers={"Authorization": f"Bearer {settings.llm_api_key}"},
            json=payload,
        )
        resp.raise_for_status()
        data = resp.json()
    text = data["choices"][0]["message"].get("content") or ""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    parsed = json.loads(text[start : end + 1])
    if not isinstance(parsed, dict):
        return None
    return parsed


async def evaluate_with_fallback(
    results: dict[str, Any], acceptance: list[str] | None = None
) -> dict[str, Any]:
    deterministic = evaluate_results(results, acceptance)
    try:
        model = await evaluate_with_model(results, acceptance)
    except Exception:  # noqa: BLE001
        model = None
    if model is None:
        return deterministic
    return merge_model_evaluation(deterministic, model)
