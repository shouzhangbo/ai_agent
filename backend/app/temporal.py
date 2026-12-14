from typing import Any

from app.config import settings

_client: Any = None


async def get_client() -> Any:
    global _client
    if _client is None:
        from temporalio.client import Client

        _client = await Client.connect(
            settings.temporal_address, namespace=settings.temporal_namespace
        )
    return _client
