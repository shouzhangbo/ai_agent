# 总体架构

## 1. 架构风格

采用**模块化单体 + 持久化工作流运行时**。逻辑上分为控制面、运行面、工具面和数据面，首期部署为少量独立进程，而不是微服务集群。

这样既保留 Temporal 的跨进程恢复能力，又避免首期被服务发现、分布式事务和跨服务运维拖慢。

## 2. 组件

### 2.1 Control API

- FastAPI 提供 REST 和 SSE。
- 负责认证、租户上下文、参数校验、幂等请求、执行查询和控制命令。
- 通过 Temporal Client 提交、查询、发送信号和取消工作流。
- 不直接运行 LLM、MCP 或长循环。
- API 可以多实例无状态部署。

### 2.1.1 Submission Dispatcher

- 将“创建业务记录”和“向 Temporal 提交工作流”之间的窗口变成可恢复步骤。
- API 在同一事务中写入 execution 和 `workflow_dispatches`，不直接依赖即时网络调用。
- Dispatcher 领取 dispatch，以稳定 workflow ID 调用 Temporal `start_workflow`。
- Temporal 对同一 workflow ID 的重复启动使用 `WorkflowIDReusePolicy.REJECT_DUPLICATE`，不会产生第二次执行。
- Scheduler 注册和触发也使用同类持久化 dispatch，避免 app/DB 与 Temporal 状态永久分叉。
- 同一角色运行 Reconciler：在投影不一致时依据 Temporal 历史修复 app 状态。
- 暂停不再需要独立 Pause Controller：暂停通过 signal + 工作流内持久等待实现（见 [持久化运行内核](durable-runtime.md#43-用户暂停和继续)）。

### 2.2 Durable Worker

- Python 进程，启动 Temporal Worker 并注册 workflow、activity 和 task queue。
- 从 Temporal 持久化历史恢复未完成工作流。
- 执行 Planner、LLM 调用编排、工具循环、HITL 和结果汇总。
- 每个副作用必须位于 activity 内。
- 支持多副本；Temporal 保证同一工作流在某一时刻只由一个 Worker 执行。

### 2.3 Scheduler

- 独立进程或 Worker 中的调度角色。
- 将应用 schedule 同步为 Temporal Schedule。
- cron 触发包装工作流，按 occurrence 幂等创建执行。
- 支持暂停、恢复、手动触发和补跑。

### 2.4 MCP Gateway

- 管理 MCP Server 注册、连接、健康检查和能力缓存。
- 提供按租户和 Agent profile 过滤的工具目录。
- 对每次调用执行鉴权、风险策略、超时、输出截断和审计。
- 不拥有工作流状态；工具调用由 Durable Worker 的 activity 发起。

### 2.5 Event Relay

- 从 MySQL outbox 读取已提交事件。
- 发布到 Redis Streams，供 SSE 网关实时消费。
- Redis 不可用时暂停转发，不丢事件；恢复后继续。
- SSE 连接先从 MySQL 重放，再切换到 Redis 实时流，避免切换窗口漏事件。

### 2.6 MySQL

使用同一个集群中的两个逻辑边界：

- `agent_platform`：租户、执行、步骤、计划、事件、outbox、产物元数据、幂等账本。
- Temporal 持久化库（`temporal` + `temporal_visibility`）：工作流历史、activity 结果、task queue、schedule、signal。

应用状态与工作流状态不是互相复制的事实来源：Temporal 负责“代码执行到哪里”，业务库负责“业务执行处于什么状态”。Temporal 持久化库由 Temporal 自行管理，不用 Alembic 修改其内部表。

### 2.7 Redis

仅用于：

- 实时事件 fan-out。
- 短期限流计数。
- 可选的热点工具目录缓存。

Redis 可以清空；清空后由 Event Relay 从 MySQL 重建实时流。

### 2.8 对象存储/工作区

- 保存附件、生成文件、报告和大型工具输出。
- 元数据在 MySQL，内容在对象存储或受控工作区卷。
- 每个工作区绑定 tenant + execution，访问时重新校验权限。
- 首期可用 MinIO 自托管 S3 兼容存储。

### 2.9 可观测性

OpenTelemetry SDK + Collector，后端可接 Prometheus、Tempo/Jaeger 和 Loki。日志、指标、trace 都携带 `tenant_id`、`execution_id`、`workflow_id`、`activity_id`。

## 3. 部署拓扑

```mermaid
flowchart LR
    C[Web / IM / Webhook] --> RP[Reverse Proxy]
    RP --> API[Control API x N]
    API --> MY[(MySQL)]
    API --> TC[Temporal Client]

    DISP[Dispatcher / Reconciler] --> MY
    DISP --> TC
    TC --> TF[Temporal Frontend]
    TF --> TS[Temporal Server]
    TS --> TP[(Temporal Persistence MySQL)]

    W[Durable Worker x N] --> TF
    W --> MY
    W --> MCP[MCP Gateway]
    W --> OSS[(Object Storage)]
    W --> LLM[LLM Providers]
    MCP --> MS[MCP Servers]

    MY --> RELAY[Outbox Relay]
    RELAY --> REDIS[(Redis Streams)]
    API --> REDIS
    API --> MY

    SCH[Scheduler] --> MY
    SCH --> TS

    API --> OTEL[OTel Collector]
    W --> OTEL
    MCP --> OTEL
```

## 4. 核心数据流

### 4.1 创建执行

1. 客户端携带 Bearer Token 和 `Idempotency-Key` 调用 `POST /v1/executions`。
2. API 从 token 解析 tenant/principal，不信任请求体中的 tenant。
3. API 在事务中创建 execution、幂等记录和 `workflow_dispatches`，状态先为 PENDING。
4. Submission Dispatcher 领取 dispatch，以稳定 `workflow_id` 调用 Temporal 启动 Root Agent Workflow。
5. 启动成功后标记 dispatch；若此处崩溃，重复以同一 workflow ID 启动会被 Temporal 拒绝重复，不产生第二次执行。
6. Worker 领取后更新业务状态为 RUNNING。
7. Planner activity 生成 DAG 并持久化。
8. Root Workflow 启动可并发的子工作流。
9. 每个 activity 通过 outbox 写事件；relay 推送 SSE。

### 4.2 恢复

1. Worker 被 kill -9。
2. 已完成的 activity 结果保存在 Temporal 持久化库。
3. 新 Worker 启动并轮询 task queue，Temporal 重放工作流历史。
4. 已完成 activity 直接返回持久化结果。
5. 未完成 activity 根据幂等键重试或进入失败状态。

### 4.3 事件读取

1. 客户端携带 `Last-Event-ID` 连接 SSE。
2. API 从 MySQL 查询该 execution 的后续事件。
3. 重放结束后记录当前最大 seq。
4. API 从 Redis 读取更新；同时用 MySQL 最大 seq 校正，防止 relay 延迟或重复。
5. Redis 故障时退化为 MySQL 轮询，功能不受影响。

## 5. 模块边界

Harness 层专项设计见 [Harness 层](harness.md)，负责执行保障、生命周期、策略、预算、事件和恢复；AgentRuntime 负责 Planner、Agent Loop、工具推理和结果汇总。

```text
backend/
  harness/
    dispatch/         # 工作流补投和调度注册
    lifecycle/        # 暂停、恢复、取消
    recovery/         # 恢复、对账、结果未知处理
    policy/           # 权限、风险、审批
    budget/           # token、时长、并发和存储预算
    scheduler/        # cron、occurrence、补跑
    events/           # event schema、outbox、relay
    audit/            # 审计日志
    observability/    # logging、metrics、tracing
  runtime/
    workflows/        # Temporal workflow，仅确定性编排
    activities/       # LLM、MCP、文件、消息等副作用
    agents/           # Planner、Agent Loop、Evaluator、多 Agent
    tools/            # MCP registry、policy、内置适配器
  app/
    api/              # HTTP/SSE 入口
    auth/             # OIDC/JWT、租户上下文
    domain/           # 实体、状态机、业务规则
    repositories/     # SQLAlchemy 数据访问
    events/           # 对外事件 schema 和 SSE 支撑
    artifacts/        # 对象存储和产物清单
    observability/    # 对外日志、指标、追踪接口；底层采集由 harness/observability 实现
  worker/             # Temporal Worker 启动与 task queue 注册
  scheduler/
  migrations/         # Alembic（仅业务库）
```

**依赖规则**

- `harness` 可以调用 `runtime` 的 workflow 接口，不调用 Agent 推理内部逻辑。
- `runtime.workflows` 可以调用 `runtime.activities` 和纯函数，不直接调用 LLM/MCP SDK。
- `runtime.activities` 不反向依赖 `workflows`。
- `api` 不 import 具体 workflow 内部循环。
- `tools` 不依赖某个 Agent 的业务提示词。
- 所有跨层业务写入通过 repository 或专用 activity 完成。

## 6. 关键决策摘要

| 决策 | 选择 | 原因 |
|---|---|---|
| 执行内核 | Temporal | 支持 MySQL 后端，workflow/activity/timer/signal/schedule/cancel/版本化语义完整 |
| 系统库 | MySQL 8.0 | 满足部署约束，业务库与 Temporal 持久化库同集群分库 |
| 实时事件 | MySQL outbox + Redis Streams | MySQL 保真，Redis 提实时性 |
| 工具 | MCP-first | 解耦工具提供方，动态发现 |
| 多 Agent | 子工作流 + 任务队列 | 每个子任务独立恢复和取消 |
| 部署 | Compose 起步 | 匹配单区域自托管和当前团队规模 |
| Agent 框架 | 不引入 LangGraph/AutoGen | 持久化内核与 Agent 循环解耦，避免框架隐式非确定性 |

详细备选方案见 [ADR](adr/README.md)。