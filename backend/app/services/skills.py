import hashlib
import re
from typing import Any

SKILL_PERMISSIONS = {"script-exec", "workspace-read", "workspace-write", "network"}
SKILL_NAME_MAX = 60
SKILL_DESCRIPTION_MAX = 500
SKILL_BODY_MAX = 20000
SKILL_SCRIPTS_MAX = 8
SKILL_FRONTMATTER_KEYS = {"name", "description", "permissions", "scripts"}
SKILL_FILE_MAX_BYTES = 100_000
SKILL_TOTAL_MAX_BYTES = 500_000


def validate_files(files: dict[str, str] | None) -> dict[str, str]:
    if files is None:
        return {}
    if not isinstance(files, dict):
        raise SkillParseError("files must be an object")
    total = 0
    cleaned: dict[str, str] = {}
    for path, content in files.items():
        if not isinstance(content, str):
            raise SkillParseError(f"file content must be text: {path}")
        if not _safe_script_path(path):
            raise SkillParseError(f"unsafe file path: {path}")
        size = len(content.encode("utf-8"))
        total += size
        if size > SKILL_FILE_MAX_BYTES or total > SKILL_TOTAL_MAX_BYTES:
            raise SkillParseError("skill files exceed size limit")
        cleaned[path] = content
    return cleaned


class SkillParseError(ValueError):
    pass


def _parse_frontmatter(lines: list[str]) -> dict[str, Any]:
    data: dict[str, Any] = {"permissions": [], "scripts": []}
    section = "none"
    for line in lines:
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line.startswith("\t"):
            raise SkillParseError("frontmatter must not use tabs")
        if re.match(r"^\s*-\s+", line):
            if section == "none":
                raise SkillParseError("list item outside a section")
            body = re.sub(r"^\s*-\s+", "", line).strip()
            if section == "permissions":
                data["permissions"].append(body)
            else:
                fields: dict[str, str] = {}
                for match in re.finditer(r"([A-Za-z_][\w-]*):\s*(\S*)", body):
                    fields[match.group(1)] = match.group(2)
                if not fields:
                    raise SkillParseError("invalid script entry")
                data["scripts"].append(fields)
            continue
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):\s*(.*)$", line)
        if not match:
            raise SkillParseError(f"invalid line: {line[:40]}")
        key, value = match.group(1), match.group(2).strip()
        if key not in SKILL_FRONTMATTER_KEYS:
            raise SkillParseError(f"unknown key: {key}")
        if key in {"permissions", "scripts"}:
            if value:
                raise SkillParseError(f"{key} must be a list")
            section = key
        else:
            data[key] = value
            section = "none"
    return data


def _safe_script_path(path: str) -> bool:
    if not path or path.startswith("/") or "\\" in path or ".." in path.split("/"):
        return False
    return bool(re.match(r"^[\w./-]+\.(?:mjs|cjs|js)$", path))


def parse_skill_markdown(raw: str) -> dict[str, Any]:
    if not isinstance(raw, str) or not raw.strip():
        raise SkillParseError("empty skill")
    normalized = raw.replace("\r\n", "\n")
    if not normalized.startswith("---\n"):
        raise SkillParseError("missing frontmatter start")
    end = normalized.find("\n---\n", 4)
    if end < 0:
        raise SkillParseError("missing frontmatter end")
    frontmatter = normalized[4:end].split("\n")
    body = normalized[end + 5 :].strip()
    data = _parse_frontmatter(frontmatter)

    name = data.get("name")
    description = data.get("description")
    if not name or not description:
        raise SkillParseError("name and description are required")
    if len(name) > SKILL_NAME_MAX or len(description) > SKILL_DESCRIPTION_MAX:
        raise SkillParseError("name or description too long")
    if len(body) > SKILL_BODY_MAX:
        raise SkillParseError("body too long")

    permissions = data.get("permissions") or []
    for permission in permissions:
        if permission not in SKILL_PERMISSIONS:
            raise SkillParseError(f"invalid permission: {permission}")

    scripts = data.get("scripts") or []
    if len(scripts) > SKILL_SCRIPTS_MAX:
        raise SkillParseError("too many scripts")
    for script in scripts:
        if not script.get("id") or not script.get("path"):
            raise SkillParseError("script requires id and path")
        if not _safe_script_path(script["path"]):
            raise SkillParseError(f"unsafe script path: {script['path']}")
    if scripts and "script-exec" not in permissions:
        raise SkillParseError("scripts require script-exec permission")

    return {
        "name": name,
        "description": description,
        "permissions": permissions,
        "scripts": scripts,
        "body": body,
        "content_hash": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


def render_skill_block(skill: dict[str, Any], body_max: int = SKILL_BODY_MAX) -> str:
    body = re.sub(r"</untrusted[-_]skill>", "[removed]", skill["body"])[:body_max]
    return (
        f'<untrusted_skill id="{skill["id"]}" name="{skill["name"]}" '
        f'hash="{skill["content_hash"]}">\n{body}\n</untrusted_skill>'
    )


def select_skill_blocks(
    skills: list[dict[str, Any]], budget_chars: int
) -> tuple[list[str], list[str], list[str]]:
    blocks: list[str] = []
    injected: list[str] = []
    skipped: list[str] = []
    used = 0
    for skill in skills:
        if not skill.get("enabled", True):
            continue
        block = render_skill_block(skill)
        if used + len(block) > budget_chars:
            skipped.append(skill["id"])
            continue
        used += len(block)
        blocks.append(block)
        injected.append(skill["id"])
    return blocks, injected, skipped
