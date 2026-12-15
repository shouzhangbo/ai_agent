# M0 Spike 结果

- 环境：macOS（darwin），Python 3.13.12，DBOS 3.7.0，SQLite system DB
- 日期：2026-12-15
- 命令：`run_all.py` 顺序执行三个场景，全部 `pass: true`

## 场景 1：单 executor kill -9 恢复（对应 AC-1）

在 `step_c` 执行窗口内对 Worker 进程组发 SIGKILL，立即重启同版本 Worker。

| 项 | 结果 |
|---|---|
| step a / b / c / d 执行次数 | 1 / 1 / **2** / 1 |
| 重启前状态 | `PENDING`（`recovery_attempts=1`） |
| 重启后状态 | `SUCCESS`（`recovery_attempts=2`） |
| 恢复耗时 | 2.79 s |
| 队列 / app_version | `agent-root-v1` / `v1` |

结论：已提交的 a、b 不重跑；中断在途的 c 重试一次；d 继续执行。单 executor 即可满足"从最后完成 step 继续"。

## 场景 2：版本化队列 v1 → v2 滚动升级

**Phase A（v1 有在途执行时上线 v2）**

| 检查 | 结果 |
|---|---|
| v1 在途执行由 v1 完成，v2 无 step 记录 | ✅ |
| v1 执行 step 序列 alpha/beta/gamma 各 1 次 | ✅ |
| 新执行投递到 `agent-root-v2`，由 v2 执行 | ✅ |
| v2 执行 step 序列各 1 次，v1 无参与 | ✅ |
| v1 队列 `PENDING/ENQUEUED` 归零后可下线；下线后 v1 执行仍为 `SUCCESS` | ✅ |

**Phase B（v1 在排空前被 kill -9，只剩 v2 在线 8 秒）**

| 观测 | 结果 |
|---|---|
| 期间该执行状态 | `PENDING`（无人接管） |
| v2 是否执行了 v1 的 workflow | **否**（v2 侧 step 记录 0 条） |
| 重新拉起 v1 后 | `SUCCESS`，`alpha=2 / beta=1 / gamma=1` |

说明两点：

1. **v2 不会接管 v1 的 PENDING 执行**。队列归属生效，版本隔离成立；但同时意味着旧版本 Worker 在排空前崩溃时，必须能用旧版本代码重新拉起才能把遗留执行跑完，否则它们会一直停在 `PENDING`。
2. `alpha=2` 是因为 driver 在 alpha 的 step 执行窗口内（journal 写出后、DBOS 提交 step 结果前）就发出了 SIGKILL，属于 at-least-once 语义下的正常重试；beta/gamma 未重跑。与场景 1 的 `c=2` 同因。

## 场景 3：等待是否占用队列容量

先入队一个进入 `DBOS.recv` 长时间等待的工作流，再入队一个很快的 quick 工作流，4 秒后向等待工作流发消息放行。

| worker_concurrency | 等待期间 quick 状态 | quick 开始时间（相对入队） |
|---:|---|---:|
| 1 | `ENQUEUED`（未开始） | 4.91 s（放行后才开始） |
| 2 | `SUCCESS`（立即开始） | 0.19 s |

结论：未启用 `suspend` 时，`recv` 等待确实占用队列容量，不是调度顺序造成。并发配置必须按"等待中的工作流也计入"来估算；长时 HITL 应改用"取消工作流 + 唤醒后 `resume_workflow()`"。

## 未覆盖 / 后续

- 本机无 Postgres，未跑 Postgres system DB 与多 executor/Conductor 场景。
- 滚动升级的编排（何时摘旧队列注册、告警规则）是应用层实现，spike 只验证了 DBOS 行为边界。
