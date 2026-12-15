"""spike driver 公共工具：进程管理、journal 观测、workflow 状态查询。"""

import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys
import time

from dbos import DBOSClient

HERE = pathlib.Path(__file__).resolve().parent
PYTHON = os.environ.get("SPIKE_PYTHON", sys.executable)


class Run:
    def __init__(self, name: str):
        self.dir = HERE / ".spike_runs" / name
        if self.dir.exists():
            shutil.rmtree(self.dir)
        self.dir.mkdir(parents=True)
        self.db = self.dir / "spike.db"
        self.journal = self.dir / "journal.jsonl"
        self.workers = []

    def spawn_worker(self, version: str = "v1", concurrency: int = 4) -> dict:
        env = dict(
            os.environ,
            SPIKE_VERSION=version,
            SPIKE_DB=str(self.db),
            SPIKE_JOURNAL=str(self.journal),
            SPIKE_CONCURRENCY=str(concurrency),
            PYTHONUNBUFFERED="1",
        )
        logpath = self.dir / f"worker-{version}-{len(self.workers)}.log"
        log = logpath.open("w")
        proc = subprocess.Popen(
            [PYTHON, str(HERE / "spike_worker.py")],
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        w = {"proc": proc, "version": version, "log": logpath, "pid": proc.pid}
        self.workers.append(w)
        return w

    def kill(self, worker: dict, sig: int = signal.SIGKILL) -> None:
        proc = worker["proc"]
        if proc.poll() is None:
            os.killpg(os.getpgid(proc.pid), sig)
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                pass

    def kill_all(self) -> None:
        for w in self.workers:
            self.kill(w)

    def records(self) -> list:
        if not self.journal.exists():
            return []
        out = []
        for line in self.journal.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        return out

    def steps(self, job: str = None) -> list:
        return [
            r
            for r in self.records()
            if r.get("kind") == "step" and (job is None or r.get("job") == job)
        ]

    def step_counts(self, job: str) -> dict:
        counts = {}
        for r in self.steps(job):
            counts[r["step"]] = counts.get(r["step"], 0) + 1
        return counts

    def wait(self, pred, timeout: float = 30, desc: str = "") -> None:
        deadline = time.time() + timeout
        while time.time() < deadline:
            if pred():
                return
            time.sleep(0.05)
        raise TimeoutError(f"wait timeout ({timeout}s): {desc}")

    def wait_worker_ready(self, worker: dict, timeout: float = 30) -> None:
        self.wait(
            lambda: any(
                r.get("kind") == "worker_ready" and r.get("pid") == worker["pid"]
                for r in self.records()
            ),
            timeout,
            desc=f"worker_ready pid={worker['pid']}",
        )

    def client(self) -> DBOSClient:
        return DBOSClient(system_database_url=f"sqlite:///{self.db}")

    def save(self, name: str, data: dict) -> None:
        (self.dir / f"{name}.json").write_text(
            json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def workflow_status(client, workflow_id: str) -> dict:
    ws = client.list_workflows(workflow_ids=[workflow_id])
    if not ws:
        return {"found": False}
    w = ws[0]
    return {
        "found": True,
        "status": w.status,
        "queue": w.queue_name,
        "app_version": w.app_version,
        "executor_id": w.executor_id,
        "recovery_attempts": getattr(w, "recovery_attempts", None),
    }


def workflow_steps(client, workflow_id: str) -> list:
    out = []
    for s in client.list_workflow_steps(workflow_id):
        d = dict(s) if isinstance(s, dict) else {"raw": str(s)}
        out.append(
            {
                "step": d.get("function_name") or d.get("step_name") or d.get("name"),
                "output": d.get("output"),
            }
        )
    return out
