from app.config import settings


class SkillScriptError(Exception):
    pass


def run_skill_script(skill, script_id: str, stdin_text: str = "") -> dict:
    permissions = skill.permissions_json or []
    if "script-exec" not in permissions:
        raise SkillScriptError("script-exec permission not declared")
    scripts = skill.scripts_json or []
    script = next((item for item in scripts if item.get("id") == script_id), None)
    if script is None:
        raise SkillScriptError("script not found")

    # Safe default: never execute arbitrary scripts without an isolated sandbox.
    if not settings.skill_sandbox_image:
        return {
            "ok": False,
            "status": "sandbox_unavailable",
            "error": "SKILL_SANDBOX_IMAGE is not configured",
        }
    return {
        "ok": False,
        "status": "sandbox_unavailable",
        "error": "sandbox execution is not enabled in this build",
    }
