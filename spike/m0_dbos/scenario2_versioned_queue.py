"""场景 2：版本化队列 v1→v2 滚动升级演练。

Phase A：v1 有在途执行时启动 v2 Worker（只注册 agent-root-v2），验证
  - v1 在途执行仍由 v1 完成，v2 不接管、不重复执行；
  - 新执行投递到 agent-root-v2，只由 v2 执行；
  - v1 队列归零后下线 v1。
Phase B：v1 在队列归零前被 kill -9，只剩 v2 在线，观测 DBOS 是否会把 v1 的
  PENDING 执行恢复到 v2 上执行（决定"排空前置条件"是否必须硬性约束）。
"""

import json
import signal
import sys
import time

from spike_lib import Run, workflow_status


def enqueue(client, workflow_name: str, version: str, workflow_id: str, job: str):
    client.enqueue(
        {
            "workflow_name": workflow_name,
            "queue_name": f"agent-root-{version}",
            "workflow_id": workflow_id,
            "app_version": version,
        },
        job,
    )


def wait_status(client, wid: str, want: str, timeout: float = 40):
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = workflow_status(client, wid)
        if st.get("status") == want:
            return st
        time.sleep(0.1)
    raise TimeoutError(f"workflow {wid} did not reach {want}: {workflow_status(client, wid)}")


def main() -> int:
    run = Run("s2-versioned-queue")
    try:
        w1 = run.spawn_worker("v1")
        run.wait_worker_ready(w1)
        client = run.client()

        # ---------- Phase A ----------
        enqueue(client, "version_demo", "v1", "job-v1-1", "job-v1-1")
        run.wait(lambda: any(s["step"] == "alpha" for s in run.steps("job-v1-1")), 20, "v1 alpha")

        # v2 在 v1 在途时上线：只注册 agent-root-v2
        w2 = run.spawn_worker("v2")
        run.wait_worker_ready(w2)

        st_v1 = wait_status(client, "job-v1-1", "SUCCESS")
        v1_records = run.steps("job-v1-1")
        v1_counts = run.step_counts("job-v1-1")
        v1_by_v2 = [r for r in v1_records if r["pid"] == w2["pid"]]

        # 新执行 → v2
        enqueue(client, "version_demo", "v2", "job-v2-1", "job-v2-1")
        st_v2 = wait_status(client, "job-v2-1", "SUCCESS")
        v2_records = run.steps("job-v2-1")
        v2_counts = run.step_counts("job-v2-1")
        v2_by_v1 = [r for r in v2_records if r["pid"] == w1["pid"]]

        # 排空检查：v1 队列无未完成
        v1_open_before_drain = [
            w.workflow_id
            for w in client.list_workflows(
                queue_name="agent-root-v1", status=["PENDING", "ENQUEUED"]
            )
        ]
        run.kill(w1, signal.SIGTERM)
        time.sleep(1.0)
        v1_open_after_drain = [
            w.workflow_id
            for w in client.list_workflows(
                queue_name="agent-root-v1", status=["PENDING", "ENQUEUED"]
            )
        ]
        st_v1_after_drain = workflow_status(client, "job-v1-1")

        # ---------- Phase B：v1 提前崩溃，v2 在线 ----------
        w1b = run.spawn_worker("v1")
        run.wait_worker_ready(w1b)
        enqueue(client, "version_demo", "v1", "job-v1-crash", "job-v1-crash")
        run.wait(lambda: any(s["step"] == "alpha" for s in run.steps("job-v1-crash")), 20, "v1b alpha")
        run.kill(w1b, signal.SIGKILL)

        # 只留 v2 在线，观察 8 秒
        time.sleep(8.0)
        crash_status_after_wait = workflow_status(client, "job-v1-crash")
        v2_took_over = [r for r in run.steps("job-v1-crash") if r["pid"] == w2["pid"]]

        # 重新拉起 v1：应能从断点恢复，已完成 step 不重跑
        w1c = run.spawn_worker("v1")
        run.wait_worker_ready(w1c)
        st_crash = wait_status(client, "job-v1-crash", "SUCCESS", timeout=40)
        crash_counts = run.step_counts("job-v1-crash")
        crash_by_v1c = [r for r in run.steps("job-v1-crash") if r["pid"] == w1c["pid"]]

        checks = {
            "v1_inflight_finished_on_v1": st_v1.get("status") == "SUCCESS" and not v1_by_v2,
            "v1_steps_not_duplicated": v1_counts == {"alpha": 1, "beta": 1, "gamma": 1},
            "v2_new_exec_on_v2": st_v2.get("status") == "SUCCESS" and not v2_by_v1,
            "v2_steps_not_duplicated": v2_counts == {"alpha": 1, "beta": 1, "gamma": 1},
            "v1_queue_drained": not v1_open_before_drain and not v1_open_after_drain,
            "v1_ok_after_removal": st_v1_after_drain.get("status") == "SUCCESS",
        }
        observations = {
            "phase_b_only_v2_online_status": crash_status_after_wait.get("status"),
            "phase_b_v2_took_over_v1_workflow": bool(v2_took_over),
            "phase_b_v2_step_records": len(v2_took_over),
            "phase_b_v1_resume_status": st_crash.get("status"),
            "phase_b_v1_resume_step_counts": crash_counts,
            "phase_b_v1c_executed_steps": sorted({r["step"] for r in crash_by_v1c}),
            "phase_b_v1_resume_app_version": st_crash.get("app_version"),
        }
        result = {
            "scenario": "versioned queue v1 -> v2 rolling upgrade",
            "checks": checks,
            "pass": all(checks.values()),
            "observations": observations,
            "v1_steps": v1_counts,
            "v2_steps": v2_counts,
            "v1_status": st_v1,
            "v2_status": st_v2,
        }
        run.save("result", result)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result["pass"] else 1
    finally:
        run.kill_all()


if __name__ == "__main__":
    sys.exit(main())
