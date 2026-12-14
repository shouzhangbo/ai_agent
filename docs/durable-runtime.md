# 持久化运行内核

## 1. 核心模型

一次执行由一棵工作流树组成：

- **Root Workflow**：一次用户或调度执行的 Temporal Workflow。
- **Task Workflow**：DAG 中的一个节点，可绑定一个 Agent profile，作为子工作流执行。
- **Activity**：一次不可拆分的副作用或计算边界，例如 LLM 请求、MCP 调用、文件写入、事件写入。

```mermaid
flowchart TD
    R[Root Workflow] --> U[Understand Activity]
    R --> P[Plan Activity]
    R --> H{Need Input?}
    H -->|Yes| W[Durable Wait]
    W --> P2[Refine Plan Activity]
    H -->|No| D[DAG Scheduler]
    P2 --> D
    D --> T1[Task Workflow A]
    D --> T2[Task Workflow B]
    D --> T3[Task Workflow C]
    T1 --> S1[LLM Activity]
    T1 --> S2[MCP Activity]
    T2 --> S3[File Activity]
    T3 --> S4[LLM Activity]
    T1 --> A[Aggregate Activity]
    T2 --> A
    T3 --> A
    A --> E[Complete]
```

## 2. Workflow 与 Activity 的边界

### Workflow 允许

- 根据已持久化输入做确定性分支。
- 调用 activity 并等待其结果。
- 调用子工作流或向 task queue 提交工作流。
- 使用 Temporal 的持久化定时器、signal、query、update。
- 计算 DAG 就绪节点、并发上限和汇总顺序。
- 使用 Temporal 提供的确定性原语：`workflow.now()`、`workflow.random()`、`workflow.uuid4()`。

### Workflow 禁止

- 直接请求 LLM、MCP、邮件、IM、浏览器。
- 直接读取系统时间、随机数或环境变量后影响控制流；`datetime.now()`、`random`、`os.environ` 一律禁止，改用 Workflow 内建确定性原语或由 activity 提供。
- 直接写文件或对象存储。
- 依赖进程内全局状态、`asyncio.Future` 或 HTTP 连接。
- 在恢复时改变已完成 activity 的逻辑 ID 或调用顺序。

> 如果一段代码需要访问网络、磁盘、当前时间或第三方 SDK，它通常应该是 activity，而不是 workflow。

### Activity 负责

- 所有网络 I/O、数据库业务写入、文件系统和进程调用。
- 输入校验、超时、重试和错误标准化。
- 幂等键检查、外部请求和结果落库。
- 结构化日志、trace 和工具审计。
- 设置 `start_to_close_timeout`、`schedule_to_close_timeout` 和 heartbeat；长工具调用需心跳。

## 3. 稳定标识

每个 activity 的逻辑 ID 由业务语义决定，或使用 Temporal 自动分配的 activity ID；不能依赖恢复时重新计数。

推荐格式（用于写入业务库与事件）：

```text
root.understand
root.plan
task:{task_id}.agent.round:{round_index}
task:{task_id}.tool:{tool_call_id}
task:{task_id}.artifact:{artifact_id}
execution:{execution_id}.event:{event_id}
```

LLM 返回的 tool call 在写入事件和 tool invocation 时生成稳定 `tool_call_id`。恢复后使用同一 ID 查询幂等账本。

## 4. 执行生命周期

### 4.1 正常执行

1. API 创建 execution、幂等记录和 `workflow_dispatches`，状态为 PENDING。
2. Submission Dispatcher 以稳定 `workflow_id` 调用 Temporal 启动 Root Workflow；同一 ID 重复启动被拒绝。
3. Worker 领取后将业务状态更新为 RUNNING。
4. Root 调用 `understand` activity，持久化需求理解结果。
5. Root 调用 `plan` activity，持久化 DAG。
6. 如果缺少必要信息，Root 进入持久化等待（`workflow.wait_condition` 等待 signal）。
7. 用户输入通过 `POST /v1/executions/{id}/input` 发送 Temporal signal。
8. Root 继续规划或执行。
9. 每个就绪任务启动 Task Workflow。
10. Task 循环由多个 activity 组成：LLM → tool call → observation → evaluation。
11. 所有任务完成后 Root 执行 aggregate activity。
12. 写完成事件并将业务状态置为 SUCCEEDED。

业务记录和 Temporal 提交不是同一个事务，因此必须通过 `workflow_dispatches` 补投。Dispatcher 重启后会扫描未完成 dispatch；提交成功但未标记时，依靠稳定 workflow ID 与 `WorkflowIDReusePolicy.REJECT_DUPLICATE` 幂等。

### 4.2 服务停止和重启

用户停止 Worker、容器或主机不会丢失工作流。

- Temporal 在持久化库中记录工作流事件历史和已完成 activity。
- 新 Worker 连接到同一 task queue 后，Temporal 重放工作流历史，从最后完成点继续。
- 已完成 activity 的结果被直接复用。
- 对崩溃时正在执行的 activity：
  - 若幂等记录已提交，复用结果。
  - 若外部请求结果未知，按工具的重试策略处理。
  - 若不可安全重试，进入 `NEEDS_ATTENTION`，由用户决定重试或跳过。

API 重启不会取消执行，因为 API 不拥有工作流任务句柄。

**长历史与 continue-as-new**：Temporal 单个工作流的 event history 有上限（默认约 50k 事件 / 50MB）。30 天执行或工具循环很多时，Root/Task Workflow 需要周期性 `continue_as_new`（传递精简后的状态），避免历史无限增长。`continue_as_new` 不重置 workflow ID 的业务幂等语义，但会开始新的一次运行（run）。

### 4.3 用户暂停和继续

平台区分两种“停止”：

| 操作 | 语义 | 恢复方式 |
|---|---|---|
| Stop Worker | 停止进程，不改业务状态 | 新 Worker 自动恢复 |
| Pause Execution | 请求执行在下一边界暂停 | `POST /resume` 发送 signal 继续 |
| Cancel Execution | 不再继续，进入终止流程 | 默认不可原地恢复；可显式 fork 为新执行 |

暂停实现（Temporal 信号驱动，不再使用 cancel 释放）：

1. API 写 `pause_requested_at`、状态 PAUSING，并向 Root Workflow 发送 `pause` signal。
2. Root 在安全边界向所有未完成子工作流转发 `pause` signal。
3. 每个工作流在当前 activity 结束后进入 `await workflow.wait_condition(lambda: self._resumed)`，并调用 activity 把业务投影置为 PAUSED。
4. 等待期间工作流不占用 Worker 执行线程，历史持久；Worker 可随时停止/重启。
5. 恢复时先恢复子任务：向子工作流发送 `resume` signal，再向 Root 发送 `resume` signal。
6. 只有业务 PAUSED 且所有子工作流已收到 resume/done 时才允许 Root 继续。

暂停是“业务状态 PAUSED + 工作流在等 resume signal”，**不再有 PAUSED 与运行时 CANCELLED 的有意映射**。如果正在执行不可中断的 MCP 调用，等待该 activity 结束或超时后再进入暂停。

### 4.4 失败与重试

取消传播由 Temporal cancellation scope 负责：父工作流取消时子工作流收到取消，activity 在下一个心跳/超时边界停止；父等待子任务清理后再置 CANCELLED。

重试分为两层：

- **框架恢复**：Worker 崩溃导致的中断，由 Temporal 重放历史自动恢复。
- **业务重试**：LLM 限流、MCP 临时错误、网络超时，由 activity 的 `RetryPolicy` 处理（`maximum_attempts`、`initial_interval`、`backoff_coefficient`、`non_retryable_error_types`）。

业务重试不能覆盖所有错误。鉴权失败、参数错误、策略拒绝通常直接进入失败或人工处理。

## 5. 幂等与去重

### 5.1 请求幂等

API 要求创建执行、创建调度和发送消息等操作携带 `Idempotency-Key`。

唯一约束：

```text
(tenant_id, operation, idempotency_key)
```

同一 key 和同一请求摘要返回原响应；同一 key 不同请求摘要返回 409。

### 5.2 工作流幂等

Root Workflow ID 使用稳定值：

```text
exec:{tenant_id}:{execution_id}
```

Task Workflow ID：

```text
task:{tenant_id}:{execution_id}:{task_id}
```

调用 Temporal 启动时使用 `WorkflowIDReusePolicy.REJECT_DUPLICATE`，重复提交同一 ID 不会产生第二次业务执行。

### 5.3 Activity 幂等

`idempotency_records` 保存：

- operation type
- stable key
- request hash
- status
- result reference
- provider request ID
- expires_at

流程：

1. activity 开启事务，查询 stable key。
2. 已成功则直接返回记录结果。
3. 未记录则执行外部调用。
4. 在事务中保存结果和完成状态。
5. 若崩溃发生在“外部成功、结果未入库”，只能按提供方能力做去重查询；无法查询时标记为结果未知，避免盲目重复。

### 5.4 外部副作用等级

| 类型 | 保证 | 说明 |
|---|---|---|
| MySQL 内事务写入 | exactly-once 业务效果 | 依赖唯一约束和事务 |
| 文件/对象写入 | 幂等覆盖 | 使用对象 key + 内容 hash |
| MCP 工具 | 取决于工具 | 优先传幂等键，危险工具要求确认 |
| LLM 生成 | 已完成 activity 不重跑 | 进行中的请求可能产生重复计费 |
| 邮件/IM/Webhook | at-least-once | 必须有 message ID 和发送账本 |

## 6. 持久化等待

HITL 不使用内存 Future。Workflow 使用 Temporal signal 与 `wait_condition` 等待输入。

```text
Workflow -> 写 waiting_for 投影（activity）
Workflow -> await workflow.wait_condition(收到 user_input 或超时)
Input API -> 发送 user_input signal
Workflow -> 校验输入并继续
```

超时使用 `workflow.sleep()` 或 `wait_condition` 的超时参数，不用 `asyncio.sleep()` 跨夜等待。

## 7. 定时执行

应用 schedule 与 Temporal Schedule 一一对应。

1. 创建 schedule 时在业务库写入 schedule 和 `schedule_register` dispatch。
2. Dispatcher 以稳定 Schedule ID 创建或更新 Temporal Schedule。
3. cron 到点启动 `ScheduledExecutionWorkflow`。
4. `ScheduledExecutionWorkflow` 使用 `(schedule_id, scheduled_for)` 生成稳定 occurrence_key，并以 `(schedule_id, occurrence_key)` 唯一约束创建 occurrence。
5. occurrence 再写入 `execution_start` dispatch，由 Dispatcher 创建 Root Workflow。
6. 暂停时暂停 Temporal Schedule；恢复时重新启用。
7. 补跑显式创建 occurrence，不能依赖自动 backfill 隐式产生大量执行。

所有 app/Temporal 注册和触发都通过持久化 dispatch 补投，避免调度器在两步之间崩溃后状态永久分叉。

## 8. 并发与队列

Temporal 的 Task Queue 承载 Worker 并发，租户配额在业务库中独立控制。

建议 task queue：

| Task Queue | 用途 | 初始并发 |
|---|---|---:|
| `agent-root` | 根执行 | 10 |
| `agent-task` | DAG 子任务 | 20 |
| `tool-heavy` | Shell/浏览器/大文件 | 4 |
| `scheduler` | 调度触发 | 2 |

Task Queue 并发是全局 Worker 容量，不是租户配额。租户配额在业务库中通过计数和原子占用实现（MySQL 事务 + 行锁）。

## 9. 版本与兼容

- 每个 execution 固定 `workflow_version` 和 `application_version`。
- 已开始执行默认使用原版本代码，直至完成。
- 修改 activity 输入/输出时递增版本，不原地改变旧历史。
- Workflow 内变更使用 Temporal 的 `workflow.get_version` / `workflow.patched` 做兼容分支；不使用未受控的代码分支。
- 大版本切换使用 Worker Build ID based versioning，让新 Worker 接管新执行、旧 Worker 排空旧执行。
- `continue_as_new` 可用于控制历史长度，但属于运行时机制，不暴露为普通“重试”。
- 升级流程见 [部署与运维](deployment.md#7-滚动升级)。

## 10. Temporal 语义边界

Temporal Workflow 从持久化事件历史恢复，`workflow.sleep()` 是持久化定时器，workflow ID 可用于幂等，task queue 支持并发和限流，schedule 支持 cron/暂停/补跑，取消在 activity 边界生效。

需要注意：

- event history 有大小上限，长流程必须规划 `continue_as_new`。
- Workflow 必须确定性：不允许直接读取系统时间/随机数/环境变量，必须用 Workflow 内建原语。
- 外部副作用仍需应用幂等，Temporal 不提供跨系统的 exactly-once。
- Task Queue 并发不等同于“同时运行的 CPU 任务数”，需要按 activity 类型拆分队列。

因此本架构把业务库 event log 作为事件事实来源，而不只依赖 Temporal 内部历史做对外展示。

## 11. 参考

- Temporal Python SDK：https://docs.temporal.io/develop/python
- Temporal 自托管：https://docs.temporal.io/self-hosted-guide/setup
- Temporal 版本化：https://docs.temporal.io/develop/python/versioning
- Temporal continue-as-new：https://docs.temporal.io/workflow-execution/continue-as-new