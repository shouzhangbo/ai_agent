import base64
import hashlib
import hmac
import logging
import time

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


def _sign(secret: str, timestamp: str) -> str:
    string_to_sign = f"{timestamp}\n{secret}"
    digest = hmac.new(
        string_to_sign.encode("utf-8"), b"", digestmod=hashlib.sha256
    ).digest()
    return base64.b64encode(digest).decode("utf-8")


async def deliver_feishu(
    text: str, webhook: str | None = None, secret: str | None = None
) -> tuple[str, str | None]:
    """Send a Feishu bot text message. Returns (status, error)."""
    webhook = webhook if webhook is not None else settings.feishu_bot_webhook
    secret = secret if secret is not None else settings.feishu_bot_secret
    if not webhook:
        logger.info("assistant notify (stub): %s", text)
        return "skipped", "notifier_unconfigured"

    payload: dict = {"msg_type": "text", "content": {"text": text}}
    if secret:
        timestamp = str(int(time.time()))
        payload["timestamp"] = timestamp
        payload["sign"] = _sign(secret, timestamp)

    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(webhook, json=payload)
            resp.raise_for_status()
        return "sent", None
    except Exception as exc:  # noqa: BLE001
        logger.warning("feishu notify failed: %s", exc)
        return "failed", str(exc)[:500]


async def send_text(text: str) -> str:
    """Send a text notification. Returns: sent | skipped | failed."""
    status, _ = await deliver_feishu(text)
    return status
