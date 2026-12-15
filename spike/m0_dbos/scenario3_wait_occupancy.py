"""场景 3：验证 DBOS 等待（recv）是否占用队列容量。

对照 worker_concurrency=1 与 =2：
- 队列里先放一个进入 DBOS.recv 长时间等待的工作流，再放一个很快的 quick 工作流；
- concurrency=1 时，若等待占用容量，quick 在等待期间不会开始；
- concurrency=2 时 quick 应立即开始，说明阻塞来自容量而非调度顺序。
"""

import json
import sys
import time

from spike_lib import Run, workflow_status


def run_case(concurrency: int) -> dict:
    run = Run(f"s3-wait-c{concurrency}")
    try:
        w = run.spawn_worker("v1", concurrency=concurrency)
        run.wait_worker_ready(w)
        client = run.client()

        client.enqueue(
            {
                "workflow_name": "wait_demo",
                "queue_name": "agent-root-v1",
                "workflow_id": "job-wait-1",
                "app_version": "v1",
            },
            "job-wait-1",
        )
        run.wait(
            lambda: any(s["step"] == "wait_start" for s in run.steps("job-wait-1")),
            20,
            "wait_start",
        )

        t0 = time.time()
        client.enqueue(
            {
                "workflow_name": "quick_demo",
                "queue_name": "agent-root-v1",
                "workflow_id": "job-quick-1",
                "app_version": "v1",
            },
            "job-quick-1",
        )

        # 观察窗口：等待中的工作流未收到消息前，quick 是否被调度
        time.sleep(4.0)
        quick_started_while_waiting = any(s["step"] == "quick" for s in run.steps("job-quick-1"))
        quick_status_during_wait = workflow_status(client, "job-quick-1").get("status")

        # 放行等待中的工作流
        client.send("job-wait-1", "go", topic="go")
        deadline = time.time() + 20
        while time.time() < deadline:
            st_q = workflow_status(client, "job-quick-1").get("status")
            st_w = workflow_status(client, "job-wait-1").get("status")
            if st_q == "SUCCESS" and st_w == "SUCCESS":
                break
            time.sleep(0.1)

        quick_records = [r for r in run.steps("job-quick-1") if r["step"] == "quick"]
        quick_started_at = (quick_records[0]["ts"] - t0) if quick_records else None

        return {
            "worker_concurrency": concurrency,
            "quick_started_while_waiting": quick_started_while_waiting,
            "quick_status_during_wait": quick_status_during_wait,
            "quick_started_after_seconds": round(quick_started_at, 2) if quick_started_at else None,
            "wait_status": workflow_status(client, "job-wait-1").get("status"),
            "quick_status": workflow_status(client, "job-quick-1").get("status"),
        }
    finally:
        run.kill_all()


def main() -> int:
    c1 = run_case(1)
    c2 = run_case(2)

    checks = {
        "concurrency_1_blocks_quick_while_waiting": c1["quick_started_while_waiting"] is False
        and c1["quick_status_during_wait"] == "ENQUEUED",
        "concurrency_1_quick_runs_after_release": c1["quick_status"] == "SUCCESS"
        and (c1["quick_started_after_seconds"] or 0) > 4.0,
        "concurrency_2_quick_runs_immediately": c2["quick_started_while_waiting"] is True
        and (c2["quick_started_after_seconds"] or 99) < 2.0,
        "both_complete": c1["wait_status"] == "SUCCESS" and c2["wait_status"] == "SUCCESS",
    }
    result = {
        "scenario": "does recv() wait occupy queue capacity",
        "checks": checks,
        "pass": all(checks.values()),
        "concurrency_1": c1,
        "concurrency_2": c2,
    }
    Run("s3-summary").save("result", result)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
