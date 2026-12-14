# Harness 层架构

## 1. Harness 是什么

Harness 是 AgentCore 的**执行保障层**。它不负责 Agent 的思考、规划和工具推理，只负责让 AgentRuntime 能够可靠、安全、可恢复地运行。

可以简单理解为：

```text
Harness = Agent 的操作系统 + 调度器 + 安全系统 + 运维控制台
AgentRuntime = Agent 的大脑 + 推理循环 + 能力执行器
```

Harness 的目标是保证：

- 执行提交不丢失
- 执行可以暂停、恢复、取消
- 执行可以跨 Worker 重启恢复
- 调度任务不重复触发
- 高风险操作经过权限和审批
- token、并发、时长和存储不失控
- 每一步都有事件、审计和追踪
- Temporal 状态和业务状态可以修复对齐

## 2. 分层位置

```text
┌─────────────────────────────────────────────┐
│ 接入层                                       │
│  Web / SSE / Webhook / IM / Schedule         │
└──────────────────────┬──────────────────────┘
                       │
┌──────────────────────▼──────────────────────┐
│ Harness 层                                   │
│  Dispatch / Lifecycle / Policy / Budget      │
│  Event / Audit / Reconcile / Recovery        │
└──────────────────────┬──────────────────────┘
                       │
┌──────────────────────▼──────────────────────┐
│ AgentRuntime 层                              │
│  Planner / DAG / Agent Loop / LLM / Tools    │
└──────────────────────┬──────────────────────┘
                       │
┌──────────────────────▼──────────────────────┐
│ 基础设施层                                   │
│  MySQL / Temporal / Redis / MCP / LLM        │
└─────────────────────────────────────────────┘
```

Harness 位于 API 和 AgentRuntime 之间，是控制面与执行面之间的桥梁。

## 3. Harness 的职责边界

### Harness 负责

- 可靠提交和补投工作流
- 暂停、恢复、取消和重试
- 生命周期状态协调
- 权限、风险策略和审批
- token、并发、时长和存储预算
- cron 调度和 occurrence 去重
- 事件写入、outbox 分发和 SSE 支撑
- Temporal 与 app 状态对账
- 审计、追踪、指标和告警
- 恢复时判断实际执行进度

### Harness 不负责

- 理解用户意图
- 拆解任务
- 选择 Agent
- 组织 prompt
- 调用 LLM 做推理决策
- 执行 MCP 工具
- 评估任务完成质量
- 汇总最终结果

这些都属于 AgentRuntime。

## 4. Harness 组件清单

| 组件 | 主要职责 | 对应文档 |
|---|---|---|
| Submission Dispatcher | 补投 Root/Task/Schedule Workflow | [durable-runtime](durable-runtime.md)、[data-model](data-model.md) |
| Pause Coordinator | 通过 signal 驱动暂停/恢复，确认子任务到达边界 | [state-machine](state-machine.md) |
| Recovery Controller | 处理 Worker 重启后的恢复、结果未知和人工介入 | [durable-runtime](durable-runtime.md) |
| Reconciler | 根据 Temporal 历史修复 app 投影 | [state-machine](state-machine.md) |
| Lifecycle Manager | 维护 execution/task/step 状态转换 | [state-machine](state-machine.md) |
| Policy Engine | 权限、风险、审批和工具策略 | [security](security.md)、[mcp-tools](mcp-tools.md) |
| Budget Guard | token、时长、并发、存储和调用预算 | [requirements](requirements.md) |
| Scheduler Service | cron、occurrence、补跑、暂停和恢复 | [durable-runtime](durable-runtime.md) |
| Event Outbox | 持久化事件并可靠分发到 Redis | [event-protocol](event-protocol.md) |
| Audit Logger | 记录认证、控制操作、工具调用和恢复 | [security](security.md) |
| Trace & Metrics | 关联 API、workflow、step、tool 调用 | [observability](observability.md) |
| Artifact Guard | 产物访问校验、配额和保留策略 | [security](security.md)、[data-model](data-model.md) |

## 5. 核心调用链

### 5.1 创建执行

```text
API
  -> 认证和租户解析
  -> 创建 Execution
  -> 创建 workflow_dispatch
  -> 提交事务
  -> 返回 202

Dispatcher
  -> 领取 dispatch
  -> 提交 Temporal Root Workflow（REJECT_DUPLICATE）
  -> 标记 submitted
  -> 写事件
```

关键点：

- API 不直接启动 Workflow。
- `workflow_dispatch` 保证创建记录和 Temporal 提交之间的窗口可恢复。
- 重复提交同一 workflow ID 不产生第二次执行。

### 5.2 Worker 恢复

```text
Worker 启动
  -> Temporal 重放未完成 Workflow 历史
  -> 已完成 Step 直接复用结果
  -> 未完成 Step 按幂等规则处理
  -> 写业务投影和事件
```

Harness 负责识别：

- 哪些 Step 已完成
- 哪些 Step 结果未知
- 哪些执行需要人工介入
- 哪些投影和 Temporal 历史不一致

### 5.3 暂停与恢复

```text
用户请求 Pause
  -> API 写 PAUSING
  -> 向 Root Workflow 发送 pause signal

Root Workflow
  -> 传播 pause 给子任务
  -> 当前 activity 结束后进入 wait_condition(_resumed)
  -> 子任务到达 PAUSED，Root 写 PAUSED

用户请求 Resume
  -> 先向子任务发送 resume signal
  -> 再向 Root 发送 resume signal
  -> 从等待点继续，不重跑已完成 activity
```

关键点：

- 暂停是“业务 PAUSED + 工作流在等 resume signal”，不再映射为运行时 CANCELLED。
- 等待期间不占用 Worker 执行线程，Worker 可随时停止/重启。
- 子任务先于父执行恢复。

### 5.4 取消

```text
用户请求 Cancel
  -> API 写 CANCELLING

Root 仍在运行
  -> Root 传播 cancel 给子任务

Root 正在暂停等待
  -> 先发送 resume 唤醒，再通过 Temporal cancellation scope 传播取消

所有子任务终态
  -> 父执行进入 CANCELLED
```

### 5.5 调度

```text
用户创建 Schedule
  -> 写入 schedule 和 schedule_register dispatch

Dispatcher
  -> 创建/更新 Temporal Schedule

cron 到点
  -> 创建 schedule_run occurrence

ScheduledExecutionWorkflow
  -> 创建 execution_start dispatch

Dispatcher
  -> 提交 Root Workflow
```

## 6. 推荐代码目录

```text
backend/
  harness/
    dispatch/
      dispatcher.py
      dispatch_store.py
      schedule_dispatcher.py

    lifecycle/
      lifecycle_manager.py
      pause_controller.py
      cancellation.py

    recovery/
      recovery_controller.py
      reconciler.py
      unknown_result.py

    policy/
      policy_engine.py
      approval.py
      risk_rules.py

    budget/
      budget_guard.py
      quota.py
      cost_tracker.py

    scheduler/
      schedule_service.py
      occurrence.py
      backfill.py

    events/
      outbox.py
      relay.py
      event_schema.py

    audit/
      audit_logger.py

    observability/
      tracing.py
      metrics.py

  runtime/
    workflows/
      root_workflow.py
      task_workflow.py
      schedule_workflow.py

    agents/
      planner.py
      agent_loop.py
      evaluator.py
      context.py
      multi_agent.py

    steps/
      llm_step.py
      mcp_step.py
      filesystem_step.py
      browser_step.py
      aggregate_step.py

    tools/
      mcp_gateway.py
      tool_resolver.py
```

## 7. Harness 与 AgentRuntime 的接口

Harness 不直接调用 Agent 的推理逻辑，只通过下面这些接口控制执行：

| Harness 调用 | 作用 |
|---|---|
| `start_workflow(workflow_id, input)` | `client.start_workflow`，重复 ID 拒绝 |
| `signal(workflow_id, name, arg)` | `handle.signal(...)`（pause/resume/user_input） |
| `cancel_workflow(workflow_id)` | `handle.cancel()` |
| `query(workflow_id, name)` | `handle.query(...)` |
| `get_result(workflow_id)` | `handle.result()` |
| `describe(workflow_id)` | 查询状态与实际完成进度 |
| `append_event(...)` | 写业务事件和 outbox |
| `update_projection(...)` | 修复 app 状态 |

AgentRuntime 只通过 Step 使用外部能力：

| AgentRuntime 使用 | 作用 |
|---|---|
| `llm_step` | 调用 LLM |
| `mcp_step` | 调用 MCP 工具 |
| `filesystem_step` | 读写工作区文件 |
| `browser_step` | 浏览器操作 |
| `aggregate_step` | 汇总结果 |

## 8. Harness 的关键状态

### 8.1 Dispatch 状态

```text
PENDING -> SUBMITTING -> SUBMITTED
                        -> FAILED
PENDING -> CANCELLED
SUBMITTING -> CANCELLED
```

Dispatcher 在提交前必须再次检查 execution 是否已取消。

### 8.2 恢复状态

```text
RUNNING -> RECOVERING -> RUNNING
                      -> NEEDS_ATTENTION
```

`NEEDS_ATTENTION` 用于外部副作用结果未知，不能盲目重试。

### 8.3 对账状态

```text
CONSISTENT
MISMATCH_DETECTED
RECONCILING
RECONCILED
```

Reconciler 以 Temporal 历史为权威，修复 app 投影，不反向修改 Temporal。

## 9. Harness 的可靠性原则

1. **先持久化，后执行**：任何外部副作用前先写幂等记录或 dispatch。
2. **稳定 ID**：workflow、task、step、tool call 都使用稳定 ID。
3. **事务边界**：状态变化和 outbox 在同一事务提交。
4. **可补投**：所有 Temporal 提交都有 dispatch 兜底。
5. **可恢复**：崩溃后根据 Temporal 历史判断真实进度。
6. **不越权**：AgentRuntime 不能绕过 Policy Engine。
7. **不失控**：预算、并发和时长有硬上限。
8. **不丢事件**：MySQL 是事件事实来源，Redis 只做分发。
9. **可审计**：所有控制操作和高风险调用都有记录。
10. **可观测**：每个 execution、step、tool call 可追踪。

## 10. Harness 的部署形态

首期 Harness 不是独立微服务，而是和 Worker 一起部署，但通过模块隔离：

| 进程 | 包含的 Harness 角色 |
|---|---|
| `agent-api` | Policy 校验、配额检查、审计入口 |
| `agent-dispatcher` | Dispatch、Pause 协调、Reconciler |
| `agent-worker` | Recovery、Step 执行、事件写入 |
| `agent-scheduler` | Schedule Service、Occurrence 管理 |
| `agent-event-relay` | Outbox Relay |
| `agent-mcp-gateway` | Tool Policy 执行、MCP 审计 |

后续规模变大后，可以把 `agent-dispatcher` 和 `agent-scheduler` 拆成独立服务，但 Harness 的逻辑边界保持不变。

## 11. 与其他文档的关系

- [architecture-overview](architecture-overview.md)：总体组件和部署拓扑
- [durable-runtime](durable-runtime.md)：Workflow/Activity、恢复、暂停、调度的底层语义
- [state-machine](state-machine.md)：execution/task/step 状态转换
- [data-model](data-model.md)：workflow_dispatches、events、outbox、幂等表
- [event-protocol](event-protocol.md)：事件和 SSE 契约
- [security](security.md)：权限、审批、沙箱和审计
- [deployment](deployment.md)：进程拆分、启动顺序和扩缩容
