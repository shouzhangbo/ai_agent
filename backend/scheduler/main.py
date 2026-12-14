import asyncio
import logging

from app.config import settings
from app.db import SessionLocal
from app.services.scheduler import run_due_schedules

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("scheduler")


async def main() -> None:
    logger.info("scheduler started")
    while True:
        try:
            with SessionLocal() as db:
                result = run_due_schedules(db)
            if any(result.values()):
                logger.info("scheduler result: %s", result)
        except Exception as exc:  # noqa: BLE001
            logger.warning("scheduler failed: %s", exc)
        await asyncio.sleep(settings.scheduler_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
