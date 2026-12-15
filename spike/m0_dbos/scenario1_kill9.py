"""场景 1：单 executor 下 kill -9 Worker，验证已完成 step 不重跑、从断点继续。

AC-1 对应：完成 step a、b，在 step c 执行中 kill -9，重启 Worker，
期望 a、b 不重跑（journal 计数为 1），c 重试，d 继续执行，最终 SUCCESS。
"""

import json
import signal
import sys
import time

from spike_lib import Run, workflow_status

VER = "v1"
QUEUE = f"agent-root-{VER}"
JOB = "job-1"
WID = "job-crash-1"


def main() -> int:
    run = Run("s1-kill9")
    try:
        w1 = run.spawn_worker(VER)
        run.wait_worker_ready(w1)
        client = run.client()

        client.enqueue(
            {
                "workflow_name": "crash_demo",
                "queue_name": QUEUE,
                "workflow_id": WID,
                "app_version": VER,
            },
            JOB,
        )

        run.wait(lambda: any(s["step"] == "b" for s in run.steps(JOB)), 20, "step b done")
        run.wait(lambda: any(s["step"] == "c" for s in run.steps(JOB)), 20, "step c started")

        run.kill(w1, signal.SIGKILL)  # 在 step c 执行窗口内强杀
        killed_at = time.time()
        before = workflow_status(client, WID)

        w2 = run.spawn_worker(VER)
        run.wait_worker_ready(w2)
        run.wait(
            lambda: workflow_status(client, WID).get("status") == "SUCCESS",
            30,
            "workflow SUCCESS after restart",
        )
        after = workflow_status(client, WID)
        counts = run.step_counts(JOB)
        recovered_after = round(time.time() - killed_at, 2)

        checks = {
            "a_ran_once": counts.get("a") == 1,
            "b_ran_once": counts.get("b") == 1,
            "d_ran_once": counts.get("d") == 1,
            "c_retried_at_least_once": counts.get("c", 0) >= 1,
            "status_success": after.get("status") == "SUCCESS",
            "queue_matches": after.get("queue") == QUEUE,
        }
        result = {
            "scenario": "single-executor kill -9 recovery",
            "checks": checks,
            "pass": all(checks.values()),
            "step_counts": counts,
            "status_before_restart": before,
            "status_after_restart": after,
            "recovered_after_seconds": recovered_after,
            "workers": [{"pid": w["pid"], "version": w["version"]} for w in run.workers],
        }
        run.save("result", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["pass"] else 1
    finally:
        run.kill_all()


if __name__ == "__main__":
    sys.exit(main())
