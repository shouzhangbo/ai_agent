import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Skill, utcnow


def upsert(
    db: Session,
    tenant_id: str,
    manifest: dict[str, Any],
    files: dict[str, str] | None = None,
) -> Skill:
    skill = db.scalar(
        select(Skill).where(
            Skill.tenant_id == tenant_id, Skill.name == manifest["name"]
        )
    )
    if skill is None:
        skill = Skill(
            id=str(uuid.uuid4()),
            tenant_id=tenant_id,
            name=manifest["name"],
            created_at=utcnow(),
        )
        db.add(skill)
    elif skill.content_hash != manifest["content_hash"]:
        skill.version = (skill.version or 1) + 1
    skill.description = manifest["description"]
    skill.content_hash = manifest["content_hash"]
    skill.body = manifest["body"]
    skill.permissions_json = manifest["permissions"]
    skill.scripts_json = manifest["scripts"]
    if files is not None:
        skill.files_json = files
    db.commit()
    db.refresh(skill)
    return skill


def list_skills(db: Session, tenant_id: str) -> list[Skill]:
    return list(
        db.scalars(
            select(Skill).where(Skill.tenant_id == tenant_id).order_by(Skill.name)
        )
    )


def get_skill(db: Session, tenant_id: str, skill_id: str) -> Skill | None:
    return db.scalar(
        select(Skill).where(Skill.tenant_id == tenant_id, Skill.id == skill_id)
    )


def set_enabled(
    db: Session, tenant_id: str, skill_id: str, enabled: bool
) -> Skill | None:
    skill = get_skill(db, tenant_id, skill_id)
    if skill is None:
        return None
    skill.enabled = enabled
    db.commit()
    db.refresh(skill)
    return skill
