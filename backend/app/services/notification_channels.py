import os
import uuid
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import AssistantNotification, utcnow
from app.repositories import assistant as assistant_repo
from app.security.urls import check_outbound_url
from app.services import notifier
from app.services.secrets import resolve_secret_ref

AdapterResult = tuple[str, str | None]
Adapter = Callable[["ChannelContext"], Awaitable[AdapterResult]]


@dataclass
class ChannelContext:
    tenant_id: str
    principal_id: str | None
    notification_id: str
    title: str
    body: str
    priority: str
    source_kind: str | None
    source_id: str | None
    channel: str
    config: dict[str, Any]


_ALIASES = {
    "im": "plugin:feishu",
    "feishu": "plugin:feishu",
    "plugin:feishu": "plugin:feishu",
    "hzb-qoder": "hzb_qoder",
    "web": "web",
    "hzb_qoder": "hzb_qoder",
}
_ADAPTERS: dict[str, Adapter] = {}


def register_adapter(channel: str, adapter: Adapter) -> None:
    _ADAPTERS[normalize_channel(channel)] = adapter


def normalize_channel(channel: str) -> str:
    value = (channel or "").strip().lower()
    if value in _ALIASES:
        return _ALIASES[value]
    if value.startswith("plugin:"):
        return value
    return value


def normalize_channels(channels: list[str] | None) -> list[str]:
    result: list[str] = []
    for channel in channels or []:
        if (channel or "").strip().lower() == "auto_send":
            continue
        normalized = normalize_channel(channel)
        if normalized and normalized not in result:
            result.append(normalized)
    return result


def _connection_config(channel_config: dict[str, Any], channel: str) -> dict[str, Any]:
    merged: dict[str, Any] = {}
    aliases = {
        "plugin:feishu": ["feishu", "im", "plugin:feishu"],
        "hzb_qoder": ["hzb-qoder", "hzb_qoder"],
    }.get(channel, [channel])
    for key in aliases:
        cfg = channel_config.get(key)
        if isinstance(cfg, dict):
            merged.update(cfg)
    return merged


def _config_value(
    cfg: dict[str, Any], key: str, ref_key: str | None = None
) -> Any:
    value = cfg.get(key)
    if value:
        return value
    ref = cfg.get(ref_key or f"{key}_ref")
    if ref:
        return resolve_secret_ref(str(ref))
    return None


async def _web_adapter(ctx: ChannelContext) -> AdapterResult:
    return "sent", None


async def _hzb_qoder_adapter(ctx: ChannelContext) -> AdapterResult:
    if ctx.config.get("enabled") is False:
        return "skipped", "channel_disabled"
    device_id = (
        ctx.config.get("device_id")
        or ctx.config.get("deviceId")
        or getattr(settings, "hzb_qoder_device_id", "hzb-qoder")
    )
    base = (settings.device_gateway_url or "").rstrip("/")
    if not base:
        return "failed", "device_gateway_unconfigured"
    payload = {
        "tenant_id": ctx.tenant_id,
        "device_id": device_id,
        "notification": {
            "id": ctx.notification_id,
            "title": ctx.title,
            "body": ctx.body,
            "priority": ctx.priority,
            "sourceKind": ctx.source_kind,
            "sourceId": ctx.source_id,
        },
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                f"{base}/internal/notify",
                json=payload,
                headers={"X-Internal-Token": settings.internal_token},
            )
        if resp.status_code >= 400:
            return "failed", f"gateway_{resp.status_code}:{resp.text[:200]}"
        data = resp.json() if resp.content else {}
        status = data.get("status")
        if status == "skipped":
            return "skipped", data.get("error") or "channel_skipped"
        if status in {"failed", "rejected"}:
            return "failed", data.get("error") or status
        return "sent", None
    except Exception as exc:  # noqa: BLE001
        return "failed", str(exc)[:500]


async def _plugin_feishu_adapter(ctx: ChannelContext) -> AdapterResult:
    if ctx.config.get("enabled") is False:
        return "skipped", "channel_disabled"
    try:
        webhook = _config_value(ctx.config, "webhook")
        secret = _config_value(ctx.config, "secret")
    except ValueError as exc:
        return "failed", str(exc)[:500]
    return await notifier.deliver_feishu(ctx.body, webhook=webhook, secret=secret)


async def _plugin_webhook_adapter(ctx: ChannelContext) -> AdapterResult:
    if ctx.config.get("enabled") is False:
        return "skipped", "channel_disabled"
    try:
        url = _config_value(ctx.config, "url")
        token = _config_value(ctx.config, "token")
    except ValueError as exc:
        return "failed", str(exc)[:500]
    if not url:
        return "skipped", "channel_unconfigured"
    allowed, reason = check_outbound_url(
        str(url), allow_loopback_http=settings.app_env != "production"
    )
    if not allowed:
        return "failed", f"url_blocked:{reason}"
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = {
        "notification_id": ctx.notification_id,
        "tenant_id": ctx.tenant_id,
        "title": ctx.title,
        "body": ctx.body,
        "priority": ctx.priority,
        "source_kind": ctx.source_kind,
        "source_id": ctx.source_id,
    }
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(str(url), json=payload, headers=headers)
            resp.raise_for_status()
        return "sent", None
    except Exception as exc:  # noqa: BLE001
        return "failed", str(exc)[:500]


def _resolve_adapter(channel: str) -> Adapter | None:
    if channel in _ADAPTERS:
        return _ADAPTERS[channel]
    if channel == "web":
        return _web_adapter
    if channel == "hzb_qoder":
        return _hzb_qoder_adapter
    if channel == "plugin:feishu":
        return _plugin_feishu_adapter
    if channel.startswith("plugin:"):
        return _plugin_webhook_adapter
    return None


def aggregate_status(rows: list[AssistantNotification]) -> str:
    statuses = {row.status for row in rows}
    if "sent" in statuses:
        return "sent"
    if "failed" in statuses:
        return "failed"
    return "skipped"


async def _deliver_row(
    db: Session,
    row: AssistantNotification,
    config: dict[str, Any],
    adapters: dict[str, Adapter] | None = None,
) -> None:
    adapter = (adapters or {}).get(row.channel) or _resolve_adapter(row.channel)
    if adapter is None:
        status, error = "skipped", "channel_unconfigured"
    else:
        ctx = ChannelContext(
            tenant_id=row.tenant_id,
            principal_id=row.principal_id,
            notification_id=row.id,
            title=row.title,
            body=row.body,
            priority=row.priority,
            source_kind=row.source_kind,
            source_id=row.source_id,
            channel=row.channel,
            config=config,
        )
        try:
            status, error = await adapter(ctx)
        except Exception as exc:  # noqa: BLE001
            status, error = "failed", str(exc)[:500]
        if status not in {"sent", "skipped", "failed"}:
            status, error = "failed", error or "invalid_adapter_status"
    row.attempts = (row.attempts or 0) + 1
    row.status = status
    row.last_error = error
    row.delivered_at = utcnow() if status == "sent" else None
    db.commit()


async def dispatch_notification(
    db: Session,
    tenant_id: str,
    text: str,
    *,
    title: str = "",
    body: str | None = None,
    principal_id: str | None = None,
    channels: list[str] | None = None,
    channel_config: dict[str, Any] | None = None,
    source_kind: str | None = None,
    source_id: str | None = None,
    priority: str = "normal",
    dedupe_key: str | None = None,
    adapters: dict[str, Adapter] | None = None,
) -> dict[str, Any]:
    prefs = None
    if channels is None or channel_config is None:
        prefs = (
            assistant_repo.get_preferences(db, tenant_id, principal_id)
            if principal_id
            else None
        )
        if prefs is None:
            prefs = assistant_repo.get_preferences(db, tenant_id)
    if channels is None:
        if prefs is not None and prefs.channels_json is not None:
            channels = prefs.channels_json
        else:
            channels = ["web"]
    if channel_config is None:
        channel_config = (prefs.channel_config_json if prefs else None) or {}

    normalized = normalize_channels(channels)
    body = text if body is None else body
    rows: list[AssistantNotification] = []
    for channel in normalized:
        if dedupe_key:
            existing = db.scalar(
                select(AssistantNotification)
                .where(
                    AssistantNotification.tenant_id == tenant_id,
                    AssistantNotification.dedupe_key == dedupe_key,
                    AssistantNotification.channel == channel,
                    AssistantNotification.status == "sent",
                )
                .order_by(AssistantNotification.created_at.desc())
                .limit(1)
            )
            if existing is not None:
                rows.append(existing)
                continue
        row = AssistantNotification(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            principal_id=principal_id,
            source_kind=source_kind,
            source_id=source_id,
            title=title[:200],
            body=body,
            priority=priority,
            channel=channel,
            status="pending",
            attempts=0,
            dedupe_key=dedupe_key,
            created_at=utcnow(),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        config = _connection_config(channel_config, channel)
        await _deliver_row(db, row, config, adapters)
        rows.append(row)
    return {
        "rows": rows,
        "channels": normalized,
        "status": aggregate_status(rows),
    }


async def retry_notification(
    db: Session,
    tenant_id: str,
    notification_id: str,
    adapters: dict[str, Adapter] | None = None,
) -> AssistantNotification | None:
    row = db.scalar(
        select(AssistantNotification).where(
            AssistantNotification.tenant_id == tenant_id,
            AssistantNotification.id == notification_id,
        )
    )
    if row is None:
        return None
    if row.status == "sent":
        return row
    prefs = None
    if row.principal_id:
        prefs = assistant_repo.get_preferences(db, tenant_id, row.principal_id)
    if prefs is None:
        prefs = assistant_repo.get_preferences(db, tenant_id)
    channel_config = (prefs.channel_config_json if prefs else None) or {}
    config = _connection_config(channel_config, row.channel)
    await _deliver_row(db, row, config, adapters)
    db.refresh(row)
    return row
