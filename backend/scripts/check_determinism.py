"""Static guard: workflow modules must stay deterministic."""
import re
import sys
from pathlib import Path

FORBIDDEN = [
    r"datetime\.now",
    r"datetime\.utcnow",
    r"random\.",
    r"os\.environ",
    r"requests\.",
    r"httpx\.",
    r"time\.time",
    r"uuid\.uuid4",
]


def scan(path: Path) -> list[str]:
    violations: list[str] = []
    for file in sorted(path.rglob("*.py")):
        text = file.read_text(encoding="utf-8")
        for pattern in FORBIDDEN:
            for match in re.finditer(pattern, text):
                line = text[: match.start()].count("\n") + 1
                violations.append(f"{file}:{line}: {pattern}")
    return violations


def main() -> None:
    workflows = Path(__file__).resolve().parents[1] / "runtime" / "workflows"
    violations = scan(workflows)
    if violations:
        print("\n".join(violations))
        raise SystemExit(1)
    print("deterministic workflow check passed")


if __name__ == "__main__":
    main()
