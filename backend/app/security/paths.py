from pathlib import Path


def safe_join(root: str, relative: str) -> str | None:
    if not relative or relative.startswith("/") or "\x00" in relative:
        return None
    base = Path(root).resolve()
    target = (base / relative).resolve()
    try:
        target.relative_to(base)
    except ValueError:
        return None
    return str(target)
