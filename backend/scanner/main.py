import asyncio
import logging

from app.config import settings
from app.db import SessionLocal
from app.services.assistant_scanner import scan_once
from app.services.connections import sync_due_connections

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("assistant-scanner")


async def main() -> None:
    logger.info("assistant scanner started")
    while True:
        try:
            with SessionLocal() as db:
                result = await scan_once(db)
                conn_result = await asyncio.to_thread(sync_due_connections, db)
            if any(result.values()):
                logger.info("scan result: %s", result)
            if any(conn_result.values()):
                logger.info("connection sync result: %s", conn_result)
        except Exception as exc:  # noqa: BLE001
            logger.warning("scan failed: %s", exc)
        await asyncio.sleep(settings.scan_interval_seconds)


if __name__ == "__main__":
    asyncio.run(main())
