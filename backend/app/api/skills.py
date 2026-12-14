from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import Principal, get_principal
from app.db import get_db
from app.repositories import skills as skills_repo
from app.services import audit
from app.services.skill_scripts import SkillScriptError, run_skill_script
from app.services.skills import (
    SkillParseError,
    parse_skill_markdown,
    validate_files,
)

router = APIRouter(prefix="/v1/skills")


class SkillCreateRequest(BaseModel):
    content: str
    files: dict[str, str] | None = None


class SkillToggleRequest(BaseModel):
    enabled: bool


def _view(skill) -> dict:
    return {
        "id": skill.id,
        "name": skill.name,
        "description": skill.description,
        "version": skill.version,
        "content_hash": skill.content_hash,
        "permissions": skill.permissions_json or [],
        "scripts": skill.scripts_json or [],
        "enabled": skill.enabled,
    }


@router.post("", status_code=201)
def create_skill(
    req: SkillCreateRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    try:
        manifest = parse_skill_markdown(req.content)
        files = validate_files(req.files)
    except SkillParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    skill = skills_repo.upsert(db, principal.tenant_id, manifest, files=files)
    audit.record(
        db,
        principal.tenant_id,
        principal.principal_id,
        "skill.create",
        "skill",
        skill.id,
        {"name": skill.name},
    )
    return _view(skill)


@router.get("")
def list_skills(
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> list[dict]:
    return [_view(skill) for skill in skills_repo.list_skills(db, principal.tenant_id)]


class RunScriptRequest(BaseModel):
    stdin: str = ""


@router.post("/{skill_id}/scripts/{script_id}/run")
def run_script(
    skill_id: str,
    script_id: str,
    req: RunScriptRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    skill = skills_repo.get_skill(db, principal.tenant_id, skill_id)
    if skill is None:
        raise HTTPException(status_code=404, detail="skill not found")
    try:
        return run_skill_script(skill, script_id, req.stdin)
    except SkillScriptError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/{skill_id}/toggle")
def toggle_skill(
    skill_id: str,
    req: SkillToggleRequest,
    principal: Principal = Depends(get_principal),
    db: Session = Depends(get_db),
) -> dict:
    skill = skills_repo.set_enabled(
        db, principal.tenant_id, skill_id, req.enabled
    )
    if skill is None:
        raise HTTPException(status_code=404, detail="skill not found")
    return _view(skill)
