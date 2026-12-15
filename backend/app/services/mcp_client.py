import asyncio
from typing import Any

import httpx

_CLIENTS: dict[str, httpx.AsyncClient] = {}
_LOCK = asyncio.Lock()


async def get_client(endpoint: str, timeout: float = 30.0) -> httpx.AsyncClient:
    client = _CLIENTS.get(endpoint)
    if client is not None and not client.is_closed:
        return client
    async with _LOCK:
        client = _CLIENTS.get(endpoint)
        if client is None or client.is_closed:
            client = httpx.AsyncClient(timeout=timeout)
            _CLIENTS[endpoint] = client
        return client


async def post_json(
    endpoint: str, payload: dict[str, Any], timeout: float = 30.0
) -> dict[str, Any]:
    client = await get_client(endpoint, timeout)
    resp = await client.post(endpoint, json=payload)
    resp.raise_for_status()
    return resp.json()


async def close_all() -> None:
    async with _LOCK:
        clients = list(_CLIENTS.values())
        _CLIENTS.clear()
    for client in clients:
        await client.aclose()
