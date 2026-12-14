import asyncio
import json
from datetime import datetime

import redis.asyncio as redis
from sqlalchemy import select

from app.config import settings
from app.db import SessionLocal
from app.models import Event, Outbox


async def main() -> None:
    r = redis.from_url(settings.redis_url)
    while True:
        with SessionLocal() as db:
            rows = db.execute(
                select(Outbox, Event)
                .join(Event, Event.id == Outbox.event_id)
                .where(Outbox.published_at.is_(None))
                .order_by(Outbox.event_id)
                .limit(100)
                .with_for_update(skip_locked=True)
            ).all()
            for outbox, event in rows:
                payload = json.dumps(
                    {
                        "eventId": event.id,
                        "executionId": event.execution_id,
                        "seq": event.seq,
                        "type": event.type,
                        "payload": event.payload_json,
                    },
                    ensure_ascii=False,
                )
                try:
                    await r.xadd("events", {"data": payload})
                    outbox.published_at = datetime.utcnow()
                except Exception as exc:  # noqa: BLE001
                    outbox.attempts = (outbox.attempts or 0) + 1
                    outbox.last_error = str(exc)[:1000]
            db.commit()
        await asyncio.sleep(settings.relay_poll_seconds)


if __name__ == "__main__":
    asyncio.run(main())
