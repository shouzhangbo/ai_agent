from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.repositories import workspaces as workspace_repo

router = APIRouter(prefix="/v1/workspaces")


class CreateWorkspaceRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    storage_uri: str | None = None
    quota_bytes: int | None = Field(default=None, ge=0)


def _view(workspace) -> dict:
    return {
        "id": workspace.id,
        "name": workspace.name,
        "storage_uri": workspace.storage_uri,
        "quota_bytes": workspace.quota_bytes,
        "created_at": workspace.created_at.isoformat(),
    }


@router.post("", status_code=201)
def create_workspace(
    req: CreateWorkspaceRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    workspace = workspace_repo.create_workspace(
        db, principal.tenant_id, req.name, req.storage_uri, req.quota_bytes
    )
    return _view(workspace)


@router.get("")
def list_workspaces(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [
        _view(w) for w in workspace_repo.list_workspaces(db, principal.tenant_id)
    ]


@router.get("/{workspace_id}")
def get_workspace(
    workspace_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    workspace = workspace_repo.get_workspace(db, principal.tenant_id, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=404, detail="workspace not found")
    return _view(workspace)
