from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.repositories import agent_profiles as profile_repo

router = APIRouter(prefix="/v1/agent-profiles")


class CreateProfileRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    system_prompt: str | None = None
    model_settings: dict[str, Any] | None = Field(default=None, alias="model_config")
    tool_allowlist: list[str] | None = None
    budget: dict[str, Any] | None = None


class UpdateProfileRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    system_prompt: str | None = None
    model_settings: dict[str, Any] | None = Field(default=None, alias="model_config")
    tool_allowlist: list[str] | None = None
    budget: dict[str, Any] | None = None


def _view(profile) -> dict:
    return {
        "id": profile.id,
        "name": profile.name,
        "description": profile.description,
        "model_config": profile.model_config,
        "tool_allowlist": profile.tool_allowlist,
        "budget": profile.budget_json,
        "status": profile.status,
    }


@router.post("", status_code=201)
def create_profile(
    req: CreateProfileRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    profile = profile_repo.create_profile(
        db,
        principal.tenant_id,
        req.name,
        req.description,
        req.system_prompt,
        req.model_settings,
        req.tool_allowlist,
        req.budget,
    )
    return _view(profile)


@router.get("")
def list_profiles(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [_view(p) for p in profile_repo.list_profiles(db, principal.tenant_id)]


@router.patch("/{profile_id}")
def update_profile(
    profile_id: str,
    req: UpdateProfileRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    profile = profile_repo.update_profile(
        db,
        principal.tenant_id,
        profile_id,
        name=req.name,
        description=req.description,
        system_prompt=req.system_prompt,
        model_settings=req.model_settings,
        tool_allowlist=req.tool_allowlist,
        budget=req.budget,
    )
    if profile is None:
        raise HTTPException(status_code=404, detail="profile not found")
    return _view(profile)


@router.get("/{profile_id}")
def get_profile(
    profile_id: str,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    profile = profile_repo.get_profile(db, principal.tenant_id, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="profile not found")
    return _view(profile)
