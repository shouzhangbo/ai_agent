# 持久化运行内核

## 1. 核心模型

一次执行由一棵工作流树组成：

- **Root Workflow**：一次用户或调度执行。
- **Task Workflow**：DAG 中的一个节点，可绑定一个 Agent profile。
- **Step**：一次不可拆分的副作用或计算边界，例如 LLM 请求、MCP 调用、文件写入、事件写入。

```mermaid
flowchart TD
    R[Root Workflow] --> U[Understand Step]
    R --> P[Plan Step]
    R --> H{Need Input?}
    H -->|Yes| W[Durable Wait]
    W --> P2[Refine Plan Step]
    H -->|No| D[DAG Scheduler]
    P2 --> D
    D --> T1[Task Workflow A]
    D --> T2[Task Workflow B]
    D --> T3[Task Workflow C]
    T1 --> S1[LLM Step]
    T1 --> S2[MCP Step]
    T2 --> S3[File Step]
    T3 --> S4[LLM Step]
    T1 --> A[Aggregate Step]
    T2 --> A
    T3 --> A
    A --> E[Complete]
```

## 2. Workflow 与 Step 的边界

### Workflow 允许

- 根据已持久化输入做确定性分支。
- 调用 step 并等待其结果。
- 调用其他工作流或向队列提交工作流。
- 使用 DBOS 持久化 sleep、send/recv、event、stream。
- 计算 DAG 就绪节点、并发上限和汇总顺序。

### Workflow 禁止

- 直接请求 LLM、MCP、邮件、IM、浏览器。
- 直接读取当前时间、随机数或环境变量后影响控制流；这些值由 step 提供。
- 直接写文件或对象存储。
- 依赖进程内全局状态、`asyncio.Future` 或 HTTP 连接。
- 在恢复时改变已完成步骤的逻辑 ID。

### Step 负责

- 所有网络 I/O、数据库业务写入、文件系统和进程调用。
- 输入校验、超时、重试和错误标准化。
- 幂等键检查、外部请求和结果落库。
- 结构化日志、trace 和工具审计。

> 如果一段代码需要访问网络、磁盘、当前时间或第三方 SDK，它通常应该是 step，而不是 workflow。

## 3. 稳定步骤标识

每个 step 的逻辑 ID 由业务语义决定，不能使用随机 UUID 或恢复时重新计数。

推荐格式：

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
2. Submission Dispatcher 以稳定 `workflow_id` 提交 Root Workflow；重复提交返回原工作流。
3. Worker 领取后将业务状态更新为 RUNNING。
4. Root 调用 `understand_step`，持久化需求理解结果。
5. Root 调用 `plan_step`，持久化 DAG。
6. 如果缺少必要信息，Root 进入 durable wait。
7. 用户输入通过 `POST /v1/executions/{id}/input` 写入 durable message/event。
8. Root 继续规划或执行。
9. 每个就绪任务启动 Task Workflow。
10. Task 循环由多个 step 组成：LLM → tool call → observation → evaluation。
11. 所有任务完成后 Root 执行 aggregate step。
12. 写完成事件并将业务状态置为 SUCCEEDED。

业务记录和 DBOS 提交不是同一个事务，因此必须通过 `workflow_dispatches` 补投。Dispatcher 重启后会扫描未完成 dispatch；提交成功但未标记时，依靠稳定 workflow ID 幂等。

### 4.2 服务停止和重启

用户停止 Worker、容器或主机不会丢失工作流。

- DBOS 在 PostgreSQL 中记录工作流和已完成 step。
- 新 Worker 启动后扫描并恢复未完成工作流。
- 已完成 step 的结果被直接复用。
- 对崩溃时正在执行的 step：
  - 若幂等记录已提交，复用结果。
  - 若外部请求结果未知，按工具的重试策略处理。
  - 若不可安全重试，进入 `NEEDS_ATTENTION`，由用户决定重试或跳过。

API 重启不会取消执行，因为 API 不拥有工作流任务句柄。

### 4.3 用户暂停和继续

平台区分两种“停止”：

| 操作 | 语义 | 恢复方式 |
|---|---|---|
| Stop Worker | 停止进程，不改业务状态 | 新 Worker 自动恢复 |
| Pause Execution | 请求执行在下一边界暂停 | `POST /resume` 从最后完成 step 继续 |
| Cancel Execution | 不再继续，进入终止流程 | 默认不可原地恢复；可显式 fork 为新执行 |

暂停实现：

1. API 写 `pause_requested_at`、状态 PAUSING，并发送 durable pause signal；不立即取消 DBOS 工作流。
2. Root Workflow 在安全边界向所有未完成子工作流传播 pause signal，并等待子任务到达 PAUSED。
3. Root 调用 `mark_paused_step` 将业务投影置为 PAUSED，然后进入 durable `pause_control` wait。
4. Pause Controller 发现“业务 PAUSED + DBOS 仍在运行”后调用 `cancel_workflow()`，把运行时置为 CANCELLED 并释放 Worker。
5. 恢复接口先向所有 PAUSED 子工作流发送 resume signal 并调用 `resume_workflow()`；待子任务恢复后再向 Root 发送 resume signal 并恢复 Root。
6. 只有业务 PAUSED、DBOS CANCELLED、子任务均已停止或已成功时才允许恢复。

这里的 PAUSED 是业务状态，CANCELLED 是暂停时有意使用的 DBOS 运行时状态；两者通过暂停记录和恢复前置条件显式关联，不能把业务 PAUSED 当成 DBOS 原生状态。恢复 signal 必须先于 `resume_workflow()` 持久化，避免恢复后的工作流永久等待。

如果正在执行不可中断的 MCP 调用，等待该 step 结束或超时后再暂停。

### 4.4 失败与重试

暂停后的父执行若被取消，Root 运行时已经停止，不能依赖 Root 传播 signal。Pause Controller 直接读取持久化的子工作流关系，取消未完成子任务，确认全部到达终态后将父业务状态置为 CANCELLED。

重试分为两层：

- **框架恢复**：Worker 崩溃导致的中断，由 DBOS 自动恢复。
- **业务重试**：LLM 限流、MCP 临时错误、网络超时，由 step 的 retry policy 处理。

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

重复提交同一 ID 不会产生第二次业务执行。

### 5.3 Step 幂等

`idempotency_records` 保存：

- operation type
- stable key
- request hash
- status
- result reference
- provider request ID
- expires_at

流程分三段，外部调用期间不持有数据库事务或连接，避免长事务占用连接池和行锁：

1. **占位（短事务）**：按 stable key 查询；已成功直接返回记录结果；不存在则插入 `pending` 行并提交。
2. **执行（无事务）**：执行外部调用，独立超时；期间不持有数据库连接，也不开事务。
3. **落库（短事务）**：保存结果、`provider_request_id` 和 `succeeded/failed` 状态并提交。

若崩溃发生在"外部成功、结果未入库"，占位行仍是 `pending`：按提供方能力做去重查询；无法查询时标记为 `unknown` 并进入 `NEEDS_ATTENTION`，避免盲目重试。

### 5.4 外部副作用等级

| 类型 | 保证 | 说明 |
|---|---|---|
| Postgres 内事务写入 | exactly-once 业务效果 | 依赖唯一约束和事务 |
| 文件/对象写入 | 幂等覆盖 | 使用对象 key + 内容 hash |
| MCP 工具 | 取决于工具 | 优先传幂等键，危险工具要求确认 |
| LLM 生成 | 已完成 step 不重跑 | 进行中的请求可能产生重复计费 |
| 邮件/IM/Webhook | at-least-once | 必须有 message ID 和发送账本 |

## 6. 持久化等待

HITL 不使用内存 Future。Workflow 使用 DBOS 的 durable message/event 能力等待输入。

```text
Workflow -> set_event("waiting_for", {question, schema, timeout_at})
Workflow -> recv("user_input", timeout=durable timeout)
Input API -> append approval/input record + send durable message
Workflow -> 校验输入并继续
```

超时使用 `DBOS.sleep()` 或 durable timeout，不用 `asyncio.sleep()` 跨夜等待。

> 注意：DBOS 中的等待默认持有线程与队列容量；未启用 suspend（属 Enterprise Extensions）时，长时间 HITL 等待必须计入队列容量规划，或改用"取消工作流 + 输入到达后 `resume_workflow()`"的暂停模式。不要把"不占 Worker"当作默认假设。

## 7. 定时执行

应用 schedule 与 DBOS schedule 一一对应。

1. 创建 schedule 时在 app schema 写入 schedule 和 `schedule_register` dispatch。
2. Dispatcher 以稳定 DBOS schedule ID 注册或更新 DBOS schedule。
3. cron 到点启动 `ScheduledExecutionWorkflow`。
4. `ScheduledExecutionWorkflow` 使用 `(schedule_id, scheduled_for)` 生成稳定 occurrence_key，并以 `(schedule_id, occurrence_key)` 唯一约束创建 occurrence。
5. occurrence 再写入 `execution_start` dispatch，由 Dispatcher 创建 Root Workflow。
6. 暂停时同步暂停 DBOS schedule；恢复时重新启用。
7. 补跑显式创建 occurrence，不能依赖自动 backfill 隐式产生大量执行。

所有 app/DBOS 注册和触发都通过持久化 dispatch 补投，避免调度器在两步之间崩溃后状态永久分叉。

## 8. 并发与队列

建议队列：

| 队列 | 用途 | 初始并发 |
|---|---|---:|
| `agent-root` | 根执行 | 10 |
| `agent-task` | DAG 子任务 | 20 |
| `tool-heavy` | Shell/浏览器/大文件 | 4 |
| `scheduler` | 调度触发 | 2 |

队列并发是全局 Worker 容量，不是租户配额。租户配额在 app schema 中通过计数和原子占用实现。

队列名带版本后缀（如 `agent-root-v1`、`agent-task-v1`），同一 application 下不同版本的执行只由对应版本的 Worker 消费与恢复；同一时刻一个 Worker 只注册自己版本的队列。具体隔离与排空方式见 [部署与运维](deployment.md#7-滚动升级) 和 [ADR-0007](adr/0007-dbos-topology-and-conductor.md)。DBOS 3.7.0 实现注意：队列用 `DBOS.register_queue(...)` 注册，且必须在 `DBOS.launch()` 之后调用。

## 9. 版本与兼容

- 每个 execution 固定 `workflow_version` 和 `application_version`。
- 已开始执行默认使用原版本代码，直至完成。
- 修改 step 输入/输出时递增版本，不原地改变旧历史。
- Prompt 文本、tool schema 摘要、skill 版本随 execution 固化保存；恢复重放只读固化值，不重新读取当前配置或最新版本。
- DBOS fork 可用于从指定历史步骤创建新执行，但属于高级运维功能，不暴露为普通“重试”。
- 升级流程见 [部署与运维](deployment.md#7-滚动升级)。

## 10. DBOS 语义边界

根据官方文档，DBOS 工作流从最后完成的 step 恢复，`DBOS.sleep()` 是持久化的，workflow ID 可用于幂等，queue 支持并发和限流，schedule 支持 cron/暂停/补跑，`cancel_workflow()` 在下一个 step 边界抢占，`resume_workflow()` 从最后完成 step 恢复。

需要注意：

- workflow 级 stream 写入是 exactly-once；step 级 stream 写入是 at-least-once。
- 外部副作用仍需应用幂等。
- 全局 queue concurrency 会计入 pending workflows，不能直接等同于“同时运行的 CPU 任务数”。

因此本架构把 Postgres event log 作为事件事实来源，而不只依赖 DBOS stream。

## 11. 参考

- DBOS Workflow Tutorial：https://docs.dbos.dev/python/tutorials/workflow-tutorial
- DBOS Step Tutorial：https://docs.dbos.dev/python/tutorials/step-tutorial
- DBOS Queue Tutorial：https://docs.dbos.dev/python/tutorials/queue-tutorial
- DBOS Methods：https://docs.dbos.dev/python/reference/contexts
