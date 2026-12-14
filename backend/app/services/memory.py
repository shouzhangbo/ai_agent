import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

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
