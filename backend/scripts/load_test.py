"""Simple async load test for POST /v1/executions.

Usage:
  python -m scripts.load_test --base http://localhost:8000 --count 50 --concurrency 10
"""
import argparse
import asyncio
import time
import uuid

import httpx


async def one(client: httpx.AsyncClient, base: str, token: str, prompt: str) -> int:
    resp = await client.post(
        f"{base}/v1/executions",
        headers={"Authorization": f"Bearer {token}", "Idempotency-Key": uuid.uuid4().hex},
        json={"prompt": prompt},
    )
    return resp.status_code


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", default="http://localhost:8000")
    parser.add_argument("--token", default="dev:tenant-1:user-1")
    parser.add_argument("--count", type=int, default=50)
    parser.add_argument("--concurrency", type=int, default=10)
    parser.add_argument("--prompt", default="load test")
    args = parser.parse_args()

    sem = asyncio.Semaphore(args.concurrency)
    codes: dict[int, int] = {}
    start = time.monotonic()

    async with httpx.AsyncClient(timeout=30) as client:
        async def wrapped() -> None:
            async with sem:
                code = await one(client, args.base, args.token, args.prompt)
                codes[code] = codes.get(code, 0) + 1

        await asyncio.gather(*(wrapped() for _ in range(args.count)))

    elapsed = time.monotonic() - start
    print({"count": args.count, "codes": codes, "elapsed_s": round(elapsed, 2)})


if __name__ == "__main__":
    asyncio.run(main())
