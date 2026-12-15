# M0 Spike：DBOS 单 executor 恢复与版本化队列

对应 [ADR-0007](../../docs/adr/0007-dbos-topology-and-conductor.md) 的退出条件，用 DBOS 3.7.0 实测三条假设：

1. 单 executor 下 kill -9 Worker，重启后已完成 step 不重跑、从断点继续；
2. 版本化队列 `agent-root-v{ver}` 完成一次 v1→v2 滚动升级：旧执行不被 v2 恢复，旧队列归零后 v1 可下线；
3. 等待状态对队列容量的实际占用，给出并发配置依据。

结果见 [RESULTS.md](RESULTS.md)。

## 运行

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run_all.py        # 或单独跑 scenario1/2/3
```

- Python 3.13.12，DBOS 3.7.0。
- system DB 使用 SQLite（`sqlite:///...`）：本机没有 Postgres，且 Docker 守护进程不可用。step 恢复与队列/版本语义与 Postgres 后端一致，但 `executor_id` 固定为 `local`，不能覆盖多 executor 场景。
- 每次运行产物写到 `spike/.spike_runs/<scenario>/`：`spike.db`、`journal.jsonl`、`worker-*.log`、`result.json`，已被 `.gitignore` 忽略。

## 文件

| 文件 | 作用 |
|---|---|
| `spike_worker.py` | Worker 进程：按 `SPIKE_VERSION` 注册 `agent-root-{ver}` 队列并定义测试 workflow |
| `spike_lib.py` | driver 公共工具：子进程管理、journal 观测、workflow 状态查询 |
| `scenario1_kill9.py` | 场景 1 驱动：在 step c 执行窗口内 SIGKILL，重启后核对 step 计数 |
| `scenario2_versioned_queue.py` | 场景 2 驱动：v1 在途时上线 v2；Phase B 模拟 v1 提前崩溃只剩 v2 |
| `scenario3_wait_occupancy.py` | 场景 3 驱动：并发 1 与并发 2 的等待占用对照 |
| `run_all.py` | 顺序执行三个场景并汇总 |

## DBOS 3.7.0 实现细节（与文档基线核对）

- 队列对象不能直接 `Queue(...)` 构造，必须 `DBOS.register_queue(name, ...)`；且该调用会写 system DB，**必须在 `DBOS.launch()` 之后**调用，否则报 `System database accessed before DBOS was launched`。
- `DBOSClient.enqueue` 接受 `EnqueueOptions` dict（`workflow_name` / `queue_name` / `workflow_id` / `app_version`），可在非 executor 进程中投递，验证了 API/Dispatcher 用 `DBOSClient` 的设想。
- 未启用 `suspend`（Enterprise 扩展）时，`DBOS.recv` 等待会占用队列容量。

## 未覆盖

- Postgres system DB 与多 executor（Conductor）场景。
- 跨宿主/跨容器 kill，仅本机进程组 SIGKILL。
