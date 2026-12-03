# 数据模型

## 1. 数据库边界

推荐使用一个 PostgreSQL 集群：

- 数据库 `agent_platform`
- schema `app`：业务数据
- DBOS 默认 system schema：工作流、step、队列、调度和消息

生产环境可以为 DBOS 与 app 使用不同数据库角色，限制交叉访问。备份必须同时覆盖两者。

## 2. ER 概览

```mermaid
erDiagram
    TENANTS ||--o{ PRINCIPALS : has
    TENANTS ||--o{ WORKSPACES : owns
    TENANTS ||--o{ EXECUTIONS : owns
    EXECUTIONS ||--o{ EXECUTION_STEPS : contains
    EXECUTIONS ||--o{ TASKS : contains
    TASKS ||--o{ TASK_DEPENDENCIES : depends_on
    EXECUTIONS ||--o{ EVENTS : emits
    EVENTS ||--o| OUTBOX : delivered_by
    EXECUTIONS ||--o| WORKFLOW_DISPATCHES : submitted_by
    SCHEDULES ||--o{ WORKFLOW_DISPATCHES : registered_or_triggered_by
    EXECUTIONS ||--o{ ARTIFACTS : produces
    EXECUTIONS ||--o{ IDEMPOTENCY_RECORDS : deduplicates
    EXECUTIONS ||--o{ TOOL_INVOCATIONS : invokes
    TENANTS ||--o{ MCP_SERVERS : registers
    MCP_SERVERS ||--o{ MCP_TOOLS : exposes
    TENANTS ||--o{ SCHEDULES : owns
    SCHEDULES ||--o{ SCHEDULE_RUNS : triggers
    SCHEDULE_RUNS ||--o| EXECUTIONS : creates
    EXECUTIONS ||--o{ APPROVALS : waits_for
```

## 3. 核心表

### 3.1 `tenants`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 租户 |
| name | text | 显示名 |
| status | text | active/suspended |
| limits_json | jsonb | 并发、预算、保留期 |
| created_at | timestamptz | 创建时间 |

### 3.2 `principals`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 用户或服务主体 |
| tenant_id | uuid FK | 租户 |
| subject | text | OIDC subject |
| roles | text[] | 角色 |
| status | text | 状态 |

唯一约束：`(tenant_id, subject)`。

### 3.3 `workspaces`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 工作区 |
| tenant_id | uuid FK | 租户 |
| name | text | 名称 |
| storage_uri | text | 受控对象存储前缀 |
| quota_bytes | bigint | 配额 |
| created_at | timestamptz | 时间 |

### 3.4 `executions`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 执行 ID |
| tenant_id | uuid FK | 租户 |
| workspace_id | uuid FK | 工作区 |
| schedule_run_id | uuid FK nullable | 调度来源 |
| workflow_id | text unique | DBOS 根工作流 ID |
| workflow_version | text | 固定版本 |
| application_version | text | 部署版本 |
| status | text | 业务状态 |
| prompt | text | 原始任务 |
| input_json | jsonb | 附件、参数和元数据 |
| agent_profile_id | uuid FK nullable | Agent 配置 |
| max_duration_seconds | int | 最长运行时间 |
| pause_requested_at | timestamptz nullable | 暂停请求 |
| cancel_requested_at | timestamptz nullable | 取消请求 |
| started_at | timestamptz nullable | 开始时间 |
| finished_at | timestamptz nullable | 结束时间 |
| last_event_seq | bigint | 事件水位 |
| result_json | jsonb nullable | 最终结果 |
| error_json | jsonb nullable | 最终错误 |
| created_at | timestamptz | 创建时间 |

索引：

- `(tenant_id, created_at DESC)`
- `(tenant_id, status)`
- `(workspace_id, created_at DESC)`
- `(status, updated_at)` 用于恢复扫描和超时任务

### 3.5 `execution_steps`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 记录 ID |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| task_id | uuid FK nullable | 子任务 |
| logical_step_id | text | 稳定逻辑 ID |
| function_id | int nullable | DBOS step function ID |
| step_type | text | llm/mcp/file/event/... |
| status | text | 业务 step 状态 |
| attempt | int | 尝试次数 |
| input_hash | text | 输入摘要 |
| output_ref | text | 输出存储引用 |
| output_summary | jsonb | 可查询摘要 |
| started_at | timestamptz nullable | 开始 |
| finished_at | timestamptz nullable | 完成 |
| duration_ms | int nullable | 耗时 |
| error_json | jsonb nullable | 错误 |

唯一约束：`(execution_id, logical_step_id)`。

### 3.6 `tasks`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | DAG 节点 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| task_key | text | 计划内稳定 key |
| title | text | 标题 |
| agent_profile_id | uuid FK | Agent |
| status | text | 任务状态 |
| input_json | jsonb | 输入 |
| result_json | jsonb nullable | 结果 |
| retry_policy_json | jsonb | 重试策略 |
| workflow_id | text unique nullable | DBOS 子工作流 ID |
| created_at | timestamptz | 时间 |

唯一约束：`(execution_id, task_key)`。

### 3.7 `task_dependencies`

| 字段 | 类型 | 说明 |
|---|---|---|
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| task_id | uuid FK | 后继 |
| depends_on_task_id | uuid FK | 前驱 |

主键：`(task_id, depends_on_task_id)`。必须校验两个任务属于同一 execution。

### 3.8 `events`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | bigint GENERATED ALWAYS AS IDENTITY PK | 全局事件 ID |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| seq | bigint | 执行内序号 |
| type | text | 事件类型 |
| schema_version | int | 事件 schema 版本 |
| payload_json | jsonb | 事件数据 |
| trace_id | text | 追踪 |
| created_at | timestamptz | 时间 |

约束和索引：

- unique `(execution_id, seq)`
- index `(execution_id, id)`
- index `(created_at)` 用于保留策略

seq 通过 execution 行锁或原子计数器在写事件事务内分配。

### 3.9 `outbox`

| 字段 | 类型 | 说明 |
|---|---|---|
| event_id | bigint PK FK | 事件 |
| published_at | timestamptz nullable | Redis 发布时间 |
| attempts | int | 尝试次数 |
| last_error | text nullable | 最近错误 |

Relay 使用小批次和 `FOR UPDATE SKIP LOCKED`，避免多实例重复消费。重复发布可接受，SSE 端按 `(execution_id, seq)` 去重。

### 3.9.1 `workflow_dispatches`

用于补投“业务记录已创建、DBOS 工作流尚未可靠提交”的窗口，也用于 schedule 注册和触发。

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | dispatch |
| tenant_id | uuid FK | 租户 |
| kind | text | execution_start/schedule_register |
| aggregate_id | uuid | execution 或 schedule ID |
| workflow_id | text | 稳定 DBOS workflow ID |
| payload_json | jsonb | 提交参数 |
| status | text | pending/submitting/submitted/failed/cancelled |
| cancel_requested_at | timestamptz nullable | 提交前取消时间 |
| claimed_at | timestamptz nullable | 领取时间 |
| submitted_at | timestamptz nullable | 提交时间 |
| attempts | int | 尝试次数 |
| last_error | text nullable | 最近错误 |
| created_at | timestamptz | 创建时间 |

唯一约束：`(tenant_id, kind, aggregate_id, workflow_id)`。Dispatcher 使用 `FOR UPDATE SKIP LOCKED` 领取。重复提交同一 workflow ID 必须返回原工作流，不能新建业务执行。提交前取消会把 dispatch 置为 cancelled；Dispatcher 在 claim 后、提交前再次检查 aggregate 状态和 cancel 标记，已取消的 dispatch 不得启动工作流。

### 3.10 `idempotency_records`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 记录 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK nullable | 执行 |
| operation | text | API/step 操作类型 |
| idempotency_key | text | 稳定键 |
| request_hash | text | 请求摘要 |
| status | text | pending/succeeded/failed/unknown |
| response_ref | text nullable | 响应引用 |
| provider_request_id | text nullable | 提供方请求 ID |
| expires_at | timestamptz nullable | 过期时间 |

唯一约束：`(tenant_id, operation, idempotency_key)`。

### 3.11 `tool_invocations`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 调用 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| step_id | uuid FK nullable | step |
| server_id | uuid FK nullable | MCP Server |
| tool_name | text | 工具 |
| risk_level | text | 风险 |
| status | text | 状态 |
| input_hash | text | 输入摘要 |
| input_redacted | jsonb | 脱敏输入 |
| output_summary | jsonb | 输出摘要 |
| duration_ms | int | 耗时 |
| error_json | jsonb | 错误 |
| created_at | timestamptz | 时间 |

不在审计表保存完整密钥和危险参数明文。

### 3.12 `artifacts`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 产物 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| workspace_id | uuid FK | 工作区 |
| object_key | text | 对象 key |
| file_name | text | 文件名 |
| mime_type | text | MIME |
| size_bytes | bigint | 大小 |
| sha256 | text | 内容 hash |
| metadata_json | jsonb | 元数据 |
| created_at | timestamptz | 时间 |

下载时使用 execution + tenant + workspace 三重校验，不信任 object_key 参数。

### 3.13 `schedules`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 调度 |
| tenant_id | uuid FK | 租户 |
| workspace_id | uuid FK | 工作区 |
| name | text | 名称 |
| cron | text | cron 表达式 |
| timezone | text | IANA 时区 |
| status | text | active/paused/disabled |
| input_template_json | jsonb | 执行输入模板 |
| agent_profile_id | uuid FK | Agent |
| dbos_schedule_id | text unique | DBOS 调度 ID |
| next_run_at | timestamptz nullable | 下次运行 |
| created_at | timestamptz | 时间 |

### 3.14 `schedule_runs`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 触发记录 |
| tenant_id | uuid FK | 租户 |
| schedule_id | uuid FK | 调度 |
| scheduled_for | timestamptz | 计划时间 |
| occurrence_key | text | 由 `(schedule_id, scheduled_for)` 生成的稳定键 |
| status | text | 状态 |
| execution_id | uuid FK nullable | 创建的执行 |
| created_at | timestamptz | 时间 |

唯一约束：`(schedule_id, occurrence_key)`。

### 3.15 `approvals`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 审批 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| step_id | uuid FK nullable | step |
| status | text | 状态 |
| question | text | 问题 |
| input_schema | jsonb | 输入 schema |
| response_json | jsonb nullable | 响应 |
| expires_at | timestamptz nullable | 超时 |
| consumed_at | timestamptz nullable | 消费时间 |
| created_at | timestamptz | 时间 |

### 3.16 `mcp_servers` / `mcp_tools`

`mcp_servers`：租户、名称、endpoint、transport、auth_secret_ref、health、capabilities_json。

`mcp_tools`：server_id、tool_name、namespaced_name、input_schema、output_schema、risk_level、enabled、last_seen_at。

工具目录是缓存，不是权限事实来源。每次调用仍执行当前策略检查。

## 4. 租户隔离

- 所有租户业务表包含 `tenant_id`。
- API 从认证上下文注入 tenant，不接受客户端指定。
- Worker step 使用 `SET LOCAL app.tenant_id` 启用 RLS。
- 跨租户引用由外键和复合约束防止。
- DBOS system schema 不启用业务 RLS，但 workflow ID 必须包含 tenant 前缀并随机化不可猜测部分。

## 5. 数据保留

默认建议：

- 事件、审计、幂等记录：180 天。
- 执行和步骤元数据：365 天。
- 产物：按工作区配额和租户策略，默认 90 天。
- Redis Stream：24 小时，仅作为实时缓存。

删除任务必须按 tenant → execution → artifacts → events/outbox 顺序执行，并保留必要的审计摘要。

## 6. 迁移原则

- 使用 Alembic 管理 app schema。
- DBOS 自行管理 system schema，不用 Alembic 修改其内部表。
- 新增字段先允许 null，回填后再加约束。
- 事件 payload 始终带 `schema_version`，不原地改变旧事件语义。
- 大表分区按时间评估；首期不提前分区，除非事件量实测需要。
