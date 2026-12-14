"""Run golden eval tasks against a live stack via SSE.

Usage:
  python -m scripts.eval_run --base http://localhost:8000 --token dev:tenant-1:user-1
"""
import argparse
import asyncio
import json
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]


async def run_task(client: httpx.AsyncClient, base: str, token: str, task: dict):
    headers = {
        "Authorization": f"Bearer {token}",
        "Idempotency-Key": f"eval-{task['id']}-{int(time.time())}",
    }
    resp = await client.post(
        f"{base}/v1/executions", headers=headers, json={"prompt": task["prompt"]}
    )
    resp.raise_for_status()
    execution_id = resp.json()["execution"]["id"]

    seen: set[str] = set()
    async with client.stream(
        "GET",
        f"{base}/v1/executions/{execution_id}/events",
        headers={"Authorization": f"Bearer {token}"},
    ) as stream:
        async for line in stream.aiter_lines():
            if line.startswith("event: "):
                event_name = line[7:].strip()
                seen.add(event_name)
                if event_name in {"agent_done", "error"}:
                    break
    return execution_id, seen


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--token", default="dev:tenant-1:user-1")
    args = parser.parse_args()

    tasks = json.loads((ROOT / "eval/golden_tasks.json").read_text())["tasks"]
    failures: list[str] = []
    async with httpx.AsyncClient(timeout=120) as client:
        for task in tasks:
            execution_id, seen = await run_task(client, args.base, args.token, task)
            missing = [event for event in task["expected_events"] if event not in seen]
            status = "PASS" if not missing else "FAIL"
            print({"task": task["id"], "status": status, "execution": execution_id, "missing": missing})
            if missing:
                failures.append(task["id"])

    raise SystemExit(1 if failures else 0)


if __name__ == "__main__":
    asyncio.run(main())
