# ADR-0007: DBOS 部署拓扑、Conductor 取舍与版本化队列

## Status

Accepted（2026-12-15 M0 spike 通过，见下文"验证记录"）

## Context

原方案（见 [部署与运维](../deployment.md)）假设 `agent-worker` 可多副本、`agent-scheduler` 独立进程、滚动升级时新旧版本 Worker 并行。核对 DBOS 官方文档（2026-12-12）发现三条与假设冲突的事实：

1. **多进程恢复需要 Conductor**：官方 FAQ 明确 *"Conductor is required for correct workflow recovery in applications that use more than one process."* 自托管 Conductor 的免费许可 "you may connect at most one executor per application"，多 executor 需付费许可；SaaS 形态在 `console.dbos.dev`。
2. **挂起等待属商业扩展**：`suspend=True`（等待时不占线程与队列容量）属于 DBOS Enterprise Extensions，需要 Conductor。默认情况下 `recv`/`sleep` 等待仍持有线程和队列容量。
3. **application name 即数据身份**：官方说明 *"The name also identifies the application's data in its system database"*。因此不能用"两个 app name"同时运行两个代码版本，版本隔离必须另找机制。

同时确认了可依赖的能力：`DBOS.cancel_workflow()` 在 step 边界抢占、`DBOS.resume_workflow()` 从最后完成 step 重启 cancelled/failed 工作流，原方案"业务 PAUSED ↔ 运行时 CANCELLED 再 resume"的暂停设计成立。

## Decision

1. **首期单 executor**：`agent-worker` 与 `agent-scheduler` 合设于同一 DBOS executor 进程（Scheduler 为进程内角色，复用 DBOS 队列与唯一调度 ID，不做独立进程）。`agent-api`、`agent-dispatcher`、`agent-mcp-gateway`、`agent-event-relay` 只使用 `DBOSClient` 控制接口或纯数据库协作，不注册 workflow，不构成 executor。
2. **吞吐靠进程内并发**：通过 `worker_concurrency`、异步 step 和队列划分提升吞吐，不靠增加 Worker 进程。
3. **扩容前置换 Conductor**：需要 Worker 多副本时，先接入 Conductor（SaaS 或自托管付费许可），并把它作为明确的外部依赖写入部署文档与许可评估。
4. **版本隔离用版本化队列**：保持单一 application name；队列名带版本后缀 `agent-root-v{ver}`、`agent-task-v{ver}`、`tool-heavy-v{ver}`；Worker 只注册自身 `application_version` 对应队列；Dispatcher 按 `execution.workflow_version` 投递；旧队列归零后摘注册下线。旧版本镜像须保留到旧队列归零：旧 Worker 在排空前崩溃时只有旧版本能恢复其 `PENDING` 执行，新版本不会接管（M0 spike 验证）。滚动升级步骤见 [部署与运维 §7](../deployment.md#7-滚动升级)。
5. **长时 HITL 的容量口径**：未启用 suspend 时，等待中的工作流计入队列容量；超长等待优先复用"取消 + 唤醒后 resume"模式，不再假设"WAITING_USER 不占 Worker"。

## Consequences

### Positive

- 无需商业许可即可满足单区域、可恢复、步骤级续跑的核心验收（AC-1/AC-2 通过同进程重启恢复验证）。
- 运维组件少，与"模块化单体 + Compose"路线一致。
- 版本化队列不依赖 Conductor，升级/回滚路径清晰可验证。

### Negative

- 首期没有 Worker 多副本：单进程故障期间执行暂停推进，靠进程监管快速重启恢复；不能宣称 Worker 层高可用。
- 无法使用 suspend，长等待会占用队列容量，容量规划与队列并发需保守配置。
- 引入 Conductor 后，部署形态和许可成本需要重新评估。

### Neutral

- `agent-scheduler` 从独立进程收敛为 Worker 内角色，[harness.md](../harness.md) 与 [deployment.md](../deployment.md) 已同步。
- 多 Worker 是扩容选项而非首期承诺，需求文档中相关并发指标以单 executor 为前提解释。

## Alternatives Considered

### 立即接入 Conductor

恢复正确性最稳、可多副本。但引入外部 SaaS 或商业许可，与"单区域自托管"卖点冲突，且首期规模不需要。作为扩容前置条件保留。

### 两个 application name 并行跑两版本

被 "name 即数据身份" 否定：两套 system schema 无法共享恢复，跨版本查询与迁移全断。

### 换用 Temporal

天然支持多 Worker 自托管，但需引入 Server、可见性存储与额外运维，与 ADR-0001 的取舍相反；仅在确认需要多副本且不接受 Conductor 时重评。

## 验证记录（2026-12-15）

环境：macOS，Python 3.13.12，DBOS 3.7.0，SQLite system DB（本机无 Postgres，Docker 守护进程不可用）。脚本与结果见 [`spike/m0_dbos/`](../../spike/m0_dbos/README.md) 和 [`RESULTS.md`](../../spike/m0_dbos/RESULTS.md)。

| 退出条件 | 结果 |
|---|---|
| 单 executor kill -9 恢复，已完成 step 不重跑 | ✅ step a/b/c/d 计数 1/1/2/1，重启后 2.79s 恢复为 `SUCCESS` |
| 等待状态占用队列容量 | ✅ `worker_concurrency=1` 时等待期间新执行滞留 `ENQUEUED`，放行后 4.91s 才开始；并发 2 时 0.19s 开始 |
| 版本化队列 v1→v2：旧执行不被 v2 恢复 | ✅ v2 上线后 v1 在途执行仍由 v1 完成，v2 侧 step 记录为 0；新执行只落 `agent-root-v2` |
| 旧队列归零后 v1 可下线 | ✅ 队列无 `PENDING/ENQUEUED` 后停止 v1，执行仍 `SUCCESS` |

补充观测（构成一条硬性运维约束）：**v1 在排空前崩溃、只剩 v2 在线时，v1 的 `PENDING` 执行不会被 v2 接管**，8 秒内保持 `PENDING`；重新拉起 v1 后才从断点续跑成功。因此旧版本镜像必须保留到旧队列归零，且需要有"队列有未完成执行但没有对应版本执行器"的告警（见 [部署与运维 §7](../deployment.md#7-滚动升级)）。

另核对 3.7.0 API 细节：队列需用 `DBOS.register_queue(...)` 注册且必须在 `DBOS.launch()` 之后调用；`DBOSClient.enqueue` 可在非 executor 进程投递，验证了 API/Dispatcher 使用控制客户端的设想。

未覆盖：Postgres system DB、多 executor/Conductor 场景；多副本前仍须单独验证 Conductor 接入。
