"""M0 spike 的 Worker 进程（单 executor + 版本化队列）。

环境变量：
  SPIKE_VERSION       v1 / v2，决定 application_version 与队列名 agent-root-{ver}
  SPIKE_DB            SQLite system DB 文件路径
  SPIKE_JOURNAL       执行日志 JSONL 路径（用于跨进程观测 step 是否重跑）
  SPIKE_CONCURRENCY   队列 worker_concurrency，默认 4

说明：spike 使用 SQLite system DB（本机无 Postgres / Docker 守护进程）。
DBOS 3.7.0 官方支持 sqlite:// 作为 system_database_url，step 恢复与队列语义与 Postgres 一致。
"""

import json
import os
import pathlib
import time

from dbos import DBOS, Queue

VERSION = os.environ.get("SPIKE_VERSION", "v1")
DB_PATH = os.environ["SPIKE_DB"]
JOURNAL = pathlib.Path(os.environ["SPIKE_JOURNAL"])
CONCURRENCY = int(os.environ.get("SPIKE_CONCURRENCY", "4"))

QUEUE_NAME = f"agent-root-{VERSION}"

DBOS(
    config={
        "name": "spike-m0",
        "system_database_url": f"sqlite:///{DB_PATH}",
        "application_version": VERSION,
        "log_level": "WARNING",
        "console_log_level": "ERROR",
    }
)

# 版本化队列：Worker 只注册自身版本的队列。
# DBOS 3.7.0 的 register_queue 会写 system DB，必须在 DBOS.launch() 之后调用（见 main）。


def _log(kind: str, **fields) -> None:
    rec = {
        "ts": round(time.time(), 3),
        "kind": kind,
        "pid": os.getpid(),
        "version": VERSION,
        **fields,
    }
    with JOURNAL.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


# ---------- 场景 1：崩溃恢复 ----------


@DBOS.step()
def step_a(job: str) -> str:
    _log("step", job=job, step="a")
    time.sleep(0.2)
    return f"a:{job}"


@DBOS.step()
def step_b(job: str) -> str:
    _log("step", job=job, step="b")
    time.sleep(0.2)
    return f"b:{job}"


@DBOS.step()
def step_c(job: str) -> str:
    # 故意放慢，保证 driver 能在该 step 执行期间 kill -9
    _log("step", job=job, step="c")
    time.sleep(2.0)
    return f"c:{job}"


@DBOS.workflow()
def crash_demo(job: str) -> dict:
    return {
        "job": job,
        "a": step_a(job),
        "b": step_b(job),
        "c": step_c(job),
        "d": step_d(job),
    }


@DBOS.step()
def step_d(job: str) -> str:
    _log("step", job=job, step="d")
    time.sleep(0.2)
    return f"d:{job}"


# ---------- 场景 2：版本化队列 / 滚动升级 ----------


@DBOS.step()
def step_alpha(job: str) -> str:
    _log("step", job=job, step="alpha")
    time.sleep(0.2)
    return f"alpha:{job}"


@DBOS.step()
def step_beta(job: str) -> str:
    _log("step", job=job, step="beta")
    time.sleep(0.2)
    return f"beta:{job}"


@DBOS.step()
def step_gamma(job: str) -> str:
    _log("step", job=job, step="gamma")
    time.sleep(0.2)
    return f"gamma:{job}"


@DBOS.workflow()
def version_demo(job: str) -> dict:
    # 步骤之间 durable sleep，制造“升级窗口内仍有在途执行”的观察期
    out = {"alpha": step_alpha(job)}
    DBOS.sleep(3)
    out["beta"] = step_beta(job)
    DBOS.sleep(3)
    out["gamma"] = step_gamma(job)
    return out


# ---------- 场景 3：等待是否占用队列容量 ----------


@DBOS.step()
def step_marker(job: str, tag: str) -> str:
    _log("step", job=job, step=tag)
    return tag


@DBOS.workflow()
def wait_demo(job: str) -> dict:
    step_marker(job, "wait_start")
    msg = DBOS.recv("go", timeout_seconds=600)
    step_marker(job, "wait_end")
    return {"job": job, "msg": msg}


@DBOS.workflow()
def quick_demo(job: str) -> dict:
    step_marker(job, "quick")
    return {"job": job}


if __name__ == "__main__":
    DBOS.launch()
    agent_queue = DBOS.register_queue(
        QUEUE_NAME, worker_concurrency=CONCURRENCY, polling_interval_sec=0.2
    )
    _log("worker_ready", queue=QUEUE_NAME, concurrency=CONCURRENCY)
    while True:
        time.sleep(3600)
