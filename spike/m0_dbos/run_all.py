"""按顺序运行三个 spike 场景，输出汇总。"""

import json
import pathlib
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCENARIOS = [
    ("s1", "scenario1_kill9.py", "s1-kill9"),
    ("s2", "scenario2_versioned_queue.py", "s2-versioned-queue"),
    ("s3", "scenario3_wait_occupancy.py", "s3-summary"),
]


def main() -> int:
    summary = {}
    for key, script, run_dir in SCENARIOS:
        print(f"=== {key}: {script} ===", flush=True)
        proc = subprocess.run([sys.executable, str(HERE / script)], cwd=HERE)
        result_file = HERE / ".spike_runs" / run_dir / "result.json"
        data = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else {}
        summary[key] = {"exit_code": proc.returncode, "pass": data.get("pass", False)}
    print(json.dumps({"summary": summary, "all_pass": all(v["pass"] for v in summary.values())}, ensure_ascii=False, indent=2))
    return 0 if all(v["pass"] for v in summary.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
