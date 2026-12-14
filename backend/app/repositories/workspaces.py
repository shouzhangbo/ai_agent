import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Workspace


def create_workspace(
    db: Session,
    tenant_id: str,
    name: str,
    storage_uri: str | None = None,
    quota_bytes: int | None = None,
) -> Workspace:
    workspace = Workspace(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        name=name,
        storage_uri=storage_uri,
        quota_bytes=quota_bytes,
    )
    db.add(workspace)
    db.commit()
    db.refresh(workspace)
    return workspace


def list_workspaces(db: Session, tenant_id: str) -> list[Workspace]:
    return list(
        db.scalars(
            select(Workspace)
            .where(Workspace.tenant_id == tenant_id)
            .order_by(Workspace.created_at.desc())
        )
    )


def get_workspace(
    db: Session, tenant_id: str, workspace_id: str
) -> Workspace | None:
    return db.scalar(
        select(Workspace).where(
            Workspace.tenant_id == tenant_id, Workspace.id == workspace_id
        )
    )
