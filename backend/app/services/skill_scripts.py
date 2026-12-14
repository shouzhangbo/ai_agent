import re
import subprocess
import tempfile
from pathlib import Path

from app.config import settings
from app.security.paths import safe_join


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

    files = skill.files_json or {}
    script_path = script.get("path")
    if script_path not in files:
        raise SkillScriptError("script file not uploaded")

    if not settings.skill_sandbox_image:
        return {
            "ok": False,
            "status": "sandbox_unavailable",
            "error": "SKILL_SANDBOX_IMAGE is not configured",
        }

    with tempfile.TemporaryDirectory() as tmp:
        for relative, content in files.items():
            target = safe_join(tmp, relative)
            if target is None:
                raise SkillScriptError(f"unsafe file path: {relative}")
            Path(target).parent.mkdir(parents=True, exist_ok=True)
            Path(target).write_text(content, encoding="utf-8")

        argv_value = script.get("argv") or ""
        if isinstance(argv_value, str):
            extra_args = [item for item in re.split(r"[,\s]+", argv_value) if item]
        else:
            extra_args = list(argv_value)

        command = [
            "docker",
            "run",
            "--rm",
            "-i",
            "--network=none",
            "--read-only",
            "--tmpfs",
            "/tmp",
            "-v",
            f"{tmp}:/skill:ro",
            settings.skill_sandbox_image,
            "node",
            f"/skill/{script_path}",
            *extra_args,
        ]
        try:
            proc = subprocess.run(
                command,
                input=stdin_text,
                capture_output=True,
                text=True,
                timeout=settings.skill_script_timeout_seconds,
            )
        except subprocess.TimeoutExpired:
            return {"ok": False, "status": "timeout"}

    return {
        "ok": proc.returncode == 0,
        "status": "ok" if proc.returncode == 0 else "error",
        "exit_code": proc.returncode,
        "stdout": (proc.stdout or "")[-4000:],
        "stderr": (proc.stderr or "")[-2000:],
    }
