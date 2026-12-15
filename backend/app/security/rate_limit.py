import threading
import time
from collections import deque

import jwt

_LOCK = threading.Lock()
_BUCKETS: dict[str, deque[float]] = {}
_REDIS = None


def _tenant_from_request(request) -> str | None:
    authorization = request.headers.get("authorization") or ""
    if not authorization.lower().startswith("bearer "):
        return None
    token = authorization[7:].strip()
    if token.startswith("dev:"):
        parts = token.split(":")
        return parts[1] if len(parts) == 3 else None
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except Exception:  # noqa: BLE001
        return None
    tenant = claims.get("tenant_id") or claims.get("tenant")
    return str(tenant) if tenant else None


def rate_limit_key(request) -> str:
    tenant = _tenant_from_request(request)
    if tenant:
        return f"tenant:{tenant}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def check_rate_limit(key: str, limit: int, window_seconds: float = 60.0) -> tuple[bool, int]:
    if limit <= 0:
        return True, 0
    now = time.monotonic()
    with _LOCK:
        bucket = _BUCKETS.setdefault(key, deque())
        while bucket and now - bucket[0] >= window_seconds:
            bucket.popleft()
        if len(bucket) >= limit:
            retry_after = max(1, int(window_seconds - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0


def reset_rate_limits() -> None:
    with _LOCK:
        _BUCKETS.clear()


async def check_rate_limit_async(
    key: str, limit: int, window_seconds: float = 60.0
) -> tuple[bool, int]:
    from app.config import settings

    if limit <= 0:
        return True, 0
    if settings.rate_limit_backend != "redis":
        return check_rate_limit(key, limit, window_seconds)
    global _REDIS
    try:
        if _REDIS is None:
            import redis.asyncio as redis

            _REDIS = redis.from_url(
                settings.redis_url,
                socket_connect_timeout=0.2,
                socket_timeout=0.2,
            )
        redis_key = f"ratelimit:{key}"
        current = await _REDIS.incr(redis_key)
        if current == 1:
            await _REDIS.expire(redis_key, int(window_seconds))
        if current > limit:
            ttl = await _REDIS.ttl(redis_key)
            return False, max(1, int(ttl or 1))
        return True, 0
    except Exception:  # noqa: BLE001
        return check_rate_limit(key, limit, window_seconds)
