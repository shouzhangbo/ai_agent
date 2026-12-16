import uuid
from datetime import datetime, timedelta
from typing import Any, Callable

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.config import settings
from app.models import CapabilityConnection, utcnow
from app.repositories import assistant as assistant_repo
from app.services.email_source import fetch_imap

Fetcher = Callable[[CapabilityConnection, int], tuple[list[dict[str, Any]], str | None]]

EMAIL_PROVIDERS = {"imap", "gmail", "outlook"}
CALENDAR_PROVIDERS = {"caldav", "google", "outlook_calendar"}
GITHUB_PROVIDERS = {"github"}
KINDS = {"email", "calendar", "github"}

_PROVIDERS: dict[tuple[str, str], Fetcher] = {
    ("email", "imap"): fetch_imap,
    ("email", "gmail"): fetch_imap,
    ("email", "outlook"): fetch_imap,
}


class NotFound(Exception):
    pass


class InvalidConnection(Exception):
    pass


class SyncFailed(Exception):
    pass


def register_provider(kind: str, provider: str, fetcher: Fetcher) -> None:
    _PROVIDERS[(kind, provider)] = fetcher


def is_configured(row: CapabilityConnection) -> bool:
    cfg = row.config_json or {}
    if row.kind == "email":
        if row.provider not in EMAIL_PROVIDERS:
            return False
        if row.auth_type not in {"password", "oauth"}:
            return False
        host = cfg.get("host") or (row.provider in {"gmail", "outlook"})
        username = cfg.get("username") or cfg.get("email")
        return bool(host and username and row.secret_ref)
    if row.kind == "calendar":
        return bool(
            row.provider in CALENDAR_PROVIDERS
            and (cfg.get("url") or cfg.get("host"))
            and row.secret_ref
        )
    if row.kind == "github":
        return bool(
            row.provider in GITHUB_PROVIDERS
            and row.secret_ref
            and (cfg.get("repo") or cfg.get("owner") or cfg.get("username"))
        )
    return False


def _validate_kind_provider(kind: str, provider: str) -> None:
    if kind not in KINDS:
        raise InvalidConnection(f"unsupported connection kind: {kind}")
    allowed = {
        "email": EMAIL_PROVIDERS,
        "calendar": CALENDAR_PROVIDERS,
        "github": GITHUB_PROVIDERS,
    }[kind]
    if provider not in allowed:
        raise InvalidConnection(f"unsupported provider for {kind}: {provider}")


def _default_auth_type(kind: str) -> str:
    return "password" if kind == "email" else "token"


def get_connection(
    db: Session, tenant_id: str, connection_id: str
) -> CapabilityConnection:
    row = db.scalar(
        select(CapabilityConnection).where(
            CapabilityConnection.tenant_id == tenant_id,
            CapabilityConnection.id == connection_id,
        )
    )
    if row is None:
        raise NotFound("connection not found")
    return row


def list_connections(
    db: Session,
    tenant_id: str,
    principal_id: str | None = None,
    kind: str | None = None,
) -> list[CapabilityConnection]:
    stmt = select(CapabilityConnection).where(
        CapabilityConnection.tenant_id == tenant_id
    )
    if principal_id:
        stmt = stmt.where(CapabilityConnection.principal_id == principal_id)
    if kind:
        stmt = stmt.where(CapabilityConnection.kind == kind)
    stmt = stmt.order_by(CapabilityConnection.created_at.desc())
    return list(db.scalars(stmt))


def create_connection(
    db: Session,
    tenant_id: str,
    principal_id: str,
    *,
    kind: str,
    provider: str,
    name: str = "default",
    auth_type: str | None = None,
    secret_ref: str | None = None,
    config: dict[str, Any] | None = None,
    scopes: list[str] | None = None,
    enabled: bool = False,
) -> CapabilityConnection:
    kind = (kind or "").strip().lower()
    provider = (provider or "").strip().lower()
    name = (name or "default").strip() or "default"
    _validate_kind_provider(kind, provider)
    row = CapabilityConnection(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        principal_id=principal_id,
        kind=kind,
        provider=provider,
        name=name,
        auth_type=(auth_type or _default_auth_type(kind)).strip().lower(),
        secret_ref=secret_ref,
        config_json=config or {},
        scopes_json=scopes or [],
        enabled=False,
        status="unconfigured",
        created_at=utcnow(),
        updated_at=utcnow(),
    )
    configured = is_configured(row)
    if configured:
        row.status = "connected"
    if enabled:
        if not configured:
            raise InvalidConnection("connection is not configured")
        row.enabled = True
    db.add(row)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise InvalidConnection("connection already exists") from exc
    db.refresh(row)
    return row


def update_connection(
    db: Session,
    tenant_id: str,
    connection_id: str,
    *,
    name: str | None = None,
    auth_type: str | None = None,
    secret_ref: str | None = None,
    config: dict[str, Any] | None = None,
    scopes: list[str] | None = None,
) -> CapabilityConnection:
    row = get_connection(db, tenant_id, connection_id)
    if name is not None:
        row.name = name.strip() or "default"
    if auth_type is not None:
        row.auth_type = auth_type.strip().lower()
    if secret_ref is not None:
        row.secret_ref = secret_ref
    if config is not None:
        row.config_json = config
    if scopes is not None:
        row.scopes_json = scopes
    configured = is_configured(row)
    if configured:
        if row.status in {"unconfigured", "disabled", "error"}:
            row.status = "connected"
        row.last_error = None
    else:
        row.status = "unconfigured"
        row.enabled = False
    row.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise InvalidConnection("connection already exists") from exc
    db.refresh(row)
    return row


def enable_connection(
    db: Session, tenant_id: str, connection_id: str
) -> CapabilityConnection:
    row = get_connection(db, tenant_id, connection_id)
    if not is_configured(row):
        raise InvalidConnection("connection is not configured")
    row.enabled = True
    row.status = "connected"
    row.last_error = None
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return row


def disable_connection(
    db: Session, tenant_id: str, connection_id: str
) -> CapabilityConnection:
    row = get_connection(db, tenant_id, connection_id)
    row.enabled = False
    row.status = "disabled"
    row.updated_at = utcnow()
    db.commit()
    db.refresh(row)
    return row


def delete_connection(db: Session, tenant_id: str, connection_id: str) -> None:
    row = get_connection(db, tenant_id, connection_id)
    db.delete(row)
    db.commit()


def sync_connection(
    db: Session,
    tenant_id: str,
    connection_id: str,
    *,
    fetcher: Fetcher | None = None,
    now: datetime | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    row = get_connection(db, tenant_id, connection_id)
    if not row.enabled:
        raise InvalidConnection("connection is not enabled")
    if not is_configured(row):
        row.enabled = False
        row.status = "unconfigured"
        db.commit()
        raise InvalidConnection("connection is not configured")
    fetch = fetcher or _PROVIDERS.get((row.kind, row.provider))
    if fetch is None:
        raise InvalidConnection(
            f"sync not supported for provider: {row.kind}/{row.provider}"
        )
    try:
        items, new_cursor = fetch(row, limit)
        ingested = 0
        source = f"{row.kind}:{row.id}"
        for item in items:
            external_id = item.get("external_id") or item.get("id")
            if external_id is None or str(external_id) == "":
                continue
            _, created = assistant_repo.ingest_event(
                db,
                tenant_id,
                item.get("source") or source,
                str(external_id),
                item.get("event_type") or row.kind,
                item.get("payload") or {},
            )
            if created:
                ingested += 1
        if new_cursor is not None:
            row.cursor = str(new_cursor)
        row.last_sync_at = now or utcnow()
        row.status = "connected"
        row.last_error = None
        row.updated_at = utcnow()
        db.commit()
        db.refresh(row)
        return {
            "connection_id": row.id,
            "kind": row.kind,
            "provider": row.provider,
            "fetched": len(items),
            "ingested": ingested,
            "cursor": row.cursor,
        }
    except SyncFailed:
        raise
    except Exception as exc:  # noqa: BLE001
        db.rollback()
        failed = get_connection(db, tenant_id, connection_id)
        failed.status = "error"
        failed.last_error = str(exc)[:1000]
        failed.updated_at = utcnow()
        db.commit()
        raise SyncFailed(str(exc)) from exc


def sync_due_connections(
    db: Session,
    now: datetime | None = None,
    *,
    fetcher: Fetcher | None = None,
    limit: int = 20,
) -> dict[str, int]:
    now = now or utcnow()
    cutoff = now - timedelta(seconds=settings.connection_sync_interval_seconds)
    rows = list(
        db.scalars(
            select(CapabilityConnection)
            .where(
                CapabilityConnection.enabled.is_(True),
                or_(
                    CapabilityConnection.last_sync_at.is_(None),
                    CapabilityConnection.last_sync_at <= cutoff,
                ),
            )
            .order_by(CapabilityConnection.last_sync_at)
            .limit(limit)
        )
    )
    result = {"synced": 0, "ingested": 0, "failed": 0}
    for row in rows:
        try:
            outcome = sync_connection(
                db, row.tenant_id, row.id, fetcher=fetcher, now=now
            )
            result["synced"] += 1
            result["ingested"] += outcome["ingested"]
        except (InvalidConnection, SyncFailed):
            result["failed"] += 1
    return result
