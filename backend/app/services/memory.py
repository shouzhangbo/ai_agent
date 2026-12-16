import json
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import settings
from app.models import MemoryItem, utcnow


def remember(
    db: Session, tenant_id: str, principal_id: str, key: str, value: Any
) -> MemoryItem:
    item = db.scalar(
        select(MemoryItem).where(
            MemoryItem.tenant_id == tenant_id,
            MemoryItem.principal_id == principal_id,
            MemoryItem.key == key,
        )
    )
    if item is None:
        item = MemoryItem(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            principal_id=principal_id,
            key=key,
            created_at=utcnow(),
        )
        db.add(item)
    item.value_json = value
    item.deleted_at = None
    item.updated_at = utcnow()
    db.commit()
    db.refresh(item)
    return item


def get(
    db: Session, tenant_id: str, principal_id: str, key: str
) -> Any | None:
    item = db.scalar(
        select(MemoryItem).where(
            MemoryItem.tenant_id == tenant_id,
            MemoryItem.principal_id == principal_id,
            MemoryItem.key == key,
            MemoryItem.deleted_at.is_(None),
        )
    )
    return item.value_json if item is not None else None


def forget(db: Session, tenant_id: str, principal_id: str, key: str) -> bool:
    item = db.scalar(
        select(MemoryItem).where(
            MemoryItem.tenant_id == tenant_id,
            MemoryItem.principal_id == principal_id,
            MemoryItem.key == key,
            MemoryItem.deleted_at.is_(None),
        )
    )
    if item is None:
        return False
    item.deleted_at = utcnow()
    db.commit()
    return True


def list_active(
    db: Session, tenant_id: str, principal_id: str
) -> list[MemoryItem]:
    return list(
        db.scalars(
            select(MemoryItem).where(
                MemoryItem.tenant_id == tenant_id,
                MemoryItem.principal_id == principal_id,
                MemoryItem.deleted_at.is_(None),
            )
        )
    )


def enforce_limit(
    db: Session, tenant_id: str, principal_id: str, max_items: int | None = None
) -> int:
    max_items = max(1, int(max_items or settings.memory_max_items))
    rows = list(
        db.scalars(
            select(MemoryItem)
            .where(
                MemoryItem.tenant_id == tenant_id,
                MemoryItem.principal_id == principal_id,
                MemoryItem.deleted_at.is_(None),
            )
            .order_by(MemoryItem.updated_at.desc())
        )
    )
    overflow = rows[max_items:]
    now = utcnow()
    for item in overflow:
        item.deleted_at = now
    if overflow:
        db.commit()
    return len(overflow)


def extract_and_store(
    db: Session,
    tenant_id: str,
    principal_id: str,
    *,
    execution_id: str | None = None,
    prompt: str = "",
    result: Any = None,
    max_chars: int = 1000,
) -> MemoryItem | None:
    if not prompt and result is None:
        return None
    if execution_id:
        key = f"execution:{execution_id}"
    else:
        import hashlib

        digest = hashlib.sha1(
            (prompt + json.dumps(result, sort_keys=True, default=str)).encode("utf-8")
        ).hexdigest()[:16]
        key = f"execution:{digest}"
    value = {
        "prompt": prompt[:max_chars],
        "result": (result if isinstance(result, dict) else {"text": str(result)}),
    }
    encoded = json.dumps(value, ensure_ascii=False, default=str)
    if len(encoded) > max_chars * 4:
        value = {"prompt": prompt[:max_chars], "summary": encoded[: max_chars * 4]}
    item = remember(db, tenant_id, principal_id, key, value)
    enforce_limit(db, tenant_id, principal_id)
    return item
