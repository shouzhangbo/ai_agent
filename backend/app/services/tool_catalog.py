import fnmatch
import hashlib
import json
import re
from typing import Any

from sqlalchemy.orm import Session

from app.repositories import devices as device_repo
from app.repositories import mcp as mcp_repo
from app.repositories import skills as skills_repo


def _alias(kind: str, key: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9_-]", "__", key)
    raw = f"{kind}__{safe}"
    if len(raw) > 64:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()[:8]
        raw = f"{raw[:55]}_{digest}"
    return raw


def _allowed(allowlist: list[str] | None, *names: str) -> bool:
    if not allowlist:
        return True
    for pattern in allowlist:
        for name in names:
            if name == pattern or fnmatch.fnmatch(name, pattern):
                return True
    return False


def _to_spec(entry: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": entry["name"],
            "description": entry.get("description") or entry["name"],
            "parameters": entry.get("input_schema")
            or {"type": "object", "properties": {}},
        },
    }


def build_tool_catalog(
    db: Session,
    tenant_id: str,
    execution,
    profile=None,
) -> list[dict[str, Any]]:
    allowlist = profile.tool_allowlist if profile is not None else None
    used: set[str] = set()
    entries: list[dict[str, Any]] = []

    def add(
        kind: str,
        key: str,
        call_name: str,
        description: str,
        input_schema: dict | None,
        risk_level: str,
        **extra: Any,
    ) -> None:
        name = _alias(kind, key)
        base = name
        idx = 2
        while name in used:
            suffix = f"_{idx}"
            name = base[: 64 - len(suffix)] + suffix
            idx += 1
        if not _allowed(allowlist, key, call_name, name):
            return
        used.add(name)
        entries.append(
            {
                "name": name,
                "key": key,
                "kind": kind,
                "call_name": call_name,
                "description": description,
                "input_schema": input_schema or {"type": "object", "properties": {}},
                "risk_level": risk_level,
                **extra,
            }
        )

    for tool in mcp_repo.list_tools(db, tenant_id):
        if not tool.enabled:
            continue
        schema = tool.input_schema or {"type": "object", "properties": {}}
        add(
            "mcp",
            tool.namespaced_name,
            tool.namespaced_name,
            schema.get("description") if isinstance(schema, dict) else None
            or f"MCP tool {tool.namespaced_name}",
            schema,
            tool.risk_level or "medium",
            read_only=(tool.risk_level == "low"),
        )

    device_id = getattr(execution, "host_device_id", None)
    if device_id:
        for tool in device_repo.list_tools(db, tenant_id, device_id):
            if not tool.enabled:
                continue
            risk = (
                "high"
                if tool.require_approval
                else ("low" if tool.read_only else "medium")
            )
            add(
                "device",
                tool.tool_name,
                tool.tool_name,
                f"Local device tool {tool.tool_name}",
                {"type": "object", "properties": {}},
                risk,
                device_id=device_id,
                read_only=bool(tool.read_only),
            )

    for skill in skills_repo.list_skills(db, tenant_id):
        if not skill.enabled:
            continue
        if "script-exec" not in (skill.permissions_json or []):
            continue
        for script in skill.scripts_json or []:
            script_id = script.get("id")
            if not script_id:
                continue
            key = f"{skill.name}.{script_id}"
            add(
                "skill_script",
                key,
                f"{skill.id}:{script_id}",
                f"Run skill script {skill.name}/{script_id}",
                {
                    "type": "object",
                    "properties": {
                        "input": {
                            "type": "string",
                            "description": "Text passed to script stdin",
                        }
                    },
                },
                "low",
                skill_id=skill.id,
                script_id=script_id,
                read_only=True,
            )
    return entries


def tool_specs(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [_to_spec(entry) for entry in entries]


def schema_chars(entries: list[dict[str, Any]]) -> int:
    if not entries:
        return 0
    return len(json.dumps(tool_specs(entries), ensure_ascii=False))


def resolve_tool_entry(
    entries: list[dict[str, Any]], name: str | None
) -> dict[str, Any] | None:
    if not name:
        return None
    for entry in entries:
        if entry["name"] == name or entry["call_name"] == name:
            return entry
    return None
