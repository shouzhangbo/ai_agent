import asyncio

import redis.asyncio as redis

from app.config import settings
from app.db import SessionLocal
from app.services.outbox import publish_pending, prune_expired_events


async def main() -> None:
    r = redis.from_url(settings.redis_url)

    async def publish(stream: str, fields: dict) -> None:
        await r.xadd(stream, fields)

    cycles = 0
    while True:
        with SessionLocal() as db:
            await publish_pending(db, publish)
            cycles += 1
            if cycles >= 60:
                prune_expired_events(db)
                cycles = 0
        await asyncio.sleep(settings.relay_poll_seconds)


if __name__ == "__main__":
    asyncio.run(main())
