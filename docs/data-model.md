# 数据模型

## 1. 数据库边界

推荐使用一个 MySQL 8.0 集群，按逻辑库划分：

- `agent_platform`：业务数据，由 Alembic 管理。
- `temporal` + `temporal_visibility`：Temporal 持久化库，由 Temporal 自行管理。

生产环境为业务库与 Temporal 库使用不同数据库角色，限制交叉访问。备份必须同时覆盖两者。

**类型约定（本文用通用名，落地时映射到 MySQL）**：

| 本文写法 | MySQL 8.0 |
|---|---|
| `uuid` | `char(36)`（或 `binary(16)` + `UUID_TO_BIN(...,1)`） |
| `json` | `json` |
| `datetime(6)` | `datetime(6)`，统一存 UTC |
| `text[]` | `json` 数组或独立关联表 |
| `bigint GENERATED ALWAYS AS IDENTITY` | `bigint AUTO_INCREMENT` |

> 参与唯一键/主键/索引的字符串列必须用 `varchar(n)` 或 `char(n)`，不能用 `text`（MySQL 不允许对 TEXT 建无前缀唯一索引）。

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
| limits_json | json | 并发、预算、保留期 |
| created_at | datetime(6) | 创建时间 |

### 3.2 `principals`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 用户或服务主体 |
| tenant_id | uuid FK | 租户 |
| subject | varchar(255) | OIDC subject；唯一 (tenant_id, subject) |
| roles | json | 角色数组（或拆 `principal_roles` 关联表） |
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
| created_at | datetime(6) | 时间 |

### 3.4 `executions`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 执行 ID |
| tenant_id | uuid FK | 租户 |
| workspace_id | uuid FK | 工作区 |
| schedule_run_id | uuid FK nullable | 调度来源 |
| workflow_id | varchar(255) | Temporal 根工作流 ID；唯一 (tenant_id, workflow_id) |
| workflow_version | text | 固定版本 |
| application_version | text | 部署版本 |
| status | text | 业务状态 |
| prompt | text | 原始任务 |
| input_json | json | 附件、参数和元数据 |
| agent_profile_id | uuid FK nullable | Agent 配置 |
| max_duration_seconds | int | 最长运行时间 |
| pause_requested_at | datetime(6) nullable | 暂停请求 |
| cancel_requested_at | datetime(6) nullable | 取消请求 |
| started_at | datetime(6) nullable | 开始时间 |
| finished_at | datetime(6) nullable | 结束时间 |
| last_event_seq | bigint | 事件水位 |
| result_json | json nullable | 最终结果 |
| error_json | json nullable | 最终错误 |
| created_at | datetime(6) | 创建时间 |
| updated_at | datetime(6) | 更新时间（状态变更时维护） |

索引：

- `(tenant_id, created_at DESC)`
- `(tenant_id, status)`
- `(workspace_id, created_at DESC)`
- `(status, updated_at)` 用于恢复扫描和超时任务

> P2/P3 增列：`host_type`、`host_device_id`、`host_epoch`、`suspended_at`（执行宿主与 epoch 栅栏）；`created_by`（创建主体）。

### 3.5 `execution_steps`

> `step` 是业务投影名，对应一个 Temporal Activity。

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 记录 ID |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| task_id | uuid FK nullable | 子任务 |
| logical_step_id | varchar(255) | 稳定逻辑 ID |
| function_id | int nullable | Temporal activity 序号；仅调试用，不参与业务判断 |
| step_type | text | llm/mcp/file/event/... |
| status | text | 业务 step 状态 |
| attempt | int | 尝试次数 |
| input_hash | text | 输入摘要 |
| output_ref | text | 输出存储引用 |
| output_summary | json | 可查询摘要 |
| started_at | datetime(6) nullable | 开始 |
| finished_at | datetime(6) nullable | 完成 |
| duration_ms | int nullable | 耗时 |
| error_json | json nullable | 错误 |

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
| input_json | json | 输入 |
| result_json | json nullable | 结果 |
| retry_policy_json | json | 重试策略 |
| workflow_id | varchar(255) nullable | Temporal 子工作流 ID；唯一 |
| created_at | datetime(6) | 时间 |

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
| id | bigint AUTO_INCREMENT PK | 全局事件 ID |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK | 执行 |
| seq | bigint | 执行内序号 |
| type | text | 事件类型 |
| schema_version | int | 事件 schema 版本 |
| payload_json | json | 事件数据 |
| trace_id | text | 追踪 |
| created_at | datetime(6) | 时间 |

约束和索引：

- unique `(execution_id, seq)`
- index `(execution_id, id)`
- index `(created_at)` 用于保留策略

seq 通过 execution 行锁或原子计数器在写事件事务内分配。

### 3.9 `outbox`

| 字段 | 类型 | 说明 |
|---|---|---|
| event_id | bigint PK FK | 事件 |
| published_at | datetime(6) nullable | Redis 发布时间 |
| attempts | int | 尝试次数 |
| last_error | text nullable | 最近错误 |

Relay 使用小批次和 `FOR UPDATE SKIP LOCKED`，避免多实例重复消费。重复发布可接受，SSE 端按 `(execution_id, seq)` 去重。

### 3.9.1 `workflow_dispatches`

用于补投“业务记录已创建、Temporal 工作流尚未可靠提交”的窗口，也用于 schedule 注册和触发。

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | dispatch |
| tenant_id | uuid FK | 租户 |
| kind | text | execution_start/schedule_register |
| aggregate_id | uuid | execution 或 schedule ID |
| workflow_id | varchar(255) | 稳定 Temporal workflow ID |
| payload_json | json | 提交参数 |
| status | text | pending/submitting/submitted/failed/cancelled |
| cancel_requested_at | datetime(6) nullable | 提交前取消时间 |
| claimed_at | datetime(6) nullable | 领取时间 |
| submitted_at | datetime(6) nullable | 提交时间 |
| attempts | int | 尝试次数 |
| last_error | text nullable | 最近错误 |
| created_at | datetime(6) | 创建时间 |

唯一约束：`(tenant_id, kind, aggregate_id, workflow_id)`。Dispatcher 使用 `FOR UPDATE SKIP LOCKED` 领取。重复提交同一 workflow ID 必须返回原工作流，不能新建业务执行。提交前取消会把 dispatch 置为 cancelled；Dispatcher 在 claim 后、提交前再次检查 aggregate 状态和 cancel 标记，已取消的 dispatch 不得启动工作流。

### 3.10 `idempotency_records`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 记录 |
| tenant_id | uuid FK | 租户 |
| execution_id | uuid FK nullable | 执行 |
| operation | text | API/step 操作类型 |
| idempotency_key | varchar(255) | 稳定键 |
| request_hash | char(64) | 请求摘要（sha256 hex） |
| status | text | pending/succeeded/failed/unknown |
| response_ref | text nullable | 响应引用 |
| provider_request_id | text nullable | 提供方请求 ID |
| expires_at | datetime(6) nullable | 过期时间 |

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
| input_redacted | json | 脱敏输入 |
| output_summary | json | 输出摘要 |
| duration_ms | int | 耗时 |
| error_json | json | 错误 |
| created_at | datetime(6) | 时间 |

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
| metadata_json | json | 元数据 |
| created_at | datetime(6) | 时间 |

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
| input_template_json | json | 执行输入模板 |
| agent_profile_id | uuid FK | Agent |
| temporal_schedule_id | varchar(255) | Temporal 调度 ID；唯一 |
| next_run_at | datetime(6) nullable | 下次运行 |
| created_at | datetime(6) | 时间 |

### 3.14 `schedule_runs`

| 字段 | 类型 | 说明 |
|---|---|---|
| id | uuid PK | 触发记录 |
| tenant_id | uuid FK | 租户 |
| schedule_id | uuid FK | 调度 |
| scheduled_for | datetime(6) | 计划时间 |
| occurrence_key | varchar(255) | 由 `(schedule_id, scheduled_for)` 生成的稳定键 |
| status | text | 状态 |
| execution_id | uuid FK nullable | 创建的执行 |
| created_at | datetime(6) | 时间 |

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
| input_schema | json | 输入 schema |
| response_json | json nullable | 响应 |
| expires_at | datetime(6) nullable | 超时 |
| consumed_at | datetime(6) nullable | 消费时间 |
| created_at | datetime(6) | 时间 |

### 3.16 `mcp_servers` / `mcp_tools`

`mcp_servers`：租户、名称、endpoint、transport、auth_secret_ref、health、capabilities_json。

`mcp_tools`：server_id、tool_name(varchar 128)、namespaced_name(varchar 255)、input_schema、output_schema、risk_level、fingerprint(char 64)、enabled、last_seen_at；主键 `(server_id, tool_name)`。

工具目录是缓存，不是权限事实来源。每次调用仍执行当前策略检查。

### 3.17 助理（A0）

| 表 | 关键字段 |
|---|---|
| `event_inbox` | id, tenant_id, source, external_id, event_type, payload_json, status, attempts, received_at；unique(tenant_id, source, external_id) |
| `assistant_goals` | id, tenant_id, name, description, trigger_json, policy_json, enabled, created_at |
| `assistant_commitments` | id, tenant_id, source_event_id, who, what, due_at, status, confidence, evidence_ref, created_at |
| `assistant_reminders` | id, tenant_id, commitment_id, schedule, channel, status, sent_at, attempts, last_error, created_at |
| `assistant_actions` | id, tenant_id, source_event_id, execution_id, action_type, risk, approval_id, status, result_json, created_at |
| `assistant_preferences` | tenant_id, principal_id, autonomy_level, channels_json, quiet_hours_json, daily_cap, updated_at；PK(tenant_id, principal_id) |

状态：inbox `received → routed → processed | ignored | failed`；commitment `open → due → done | cancelled`；action `proposed → approved | denied → executed | failed`。

### 3.18 设备协同（P2）

| 表 | 关键字段 |
|---|---|
| `devices` | id, tenant_id, name, os, connector_version, status, capabilities_json, last_seen_at, created_at；unique(tenant_id, id) |
| `device_tools` | tenant_id, device_id, tool_name, read_only, require_approval, fingerprint, schema_hash, enabled, last_seen_at；PK(tenant_id, device_id, tool_name) |
| `local_invocations` | id, tenant_id, execution_id, step_id, device_id, tool_name, request_id(unique), status, input_hash, output_summary, artifact_ref, attempt, deadline_at, error_json, created_at |

状态：device `online → offline | revoked`；local_invocation `running → ok | error | denied | timeout | cancelled`。

### 3.19 能力层与交接（P2/P3）

| 表 | 关键字段 |
|---|---|
| `skills` | id, tenant_id, name, description, content_hash, version, body, permissions_json, scripts_json, enabled；unique(tenant_id, name) |
| `usage_records` | id, tenant_id, execution_id, step_id, kind, quantity, cost_micros, model_or_tool, created_at |
| `handoffs` | id, tenant_id, execution_id, from_host, to_host, from_device_id, to_device_id, from_epoch, to_epoch, package_ref, package_sha256, package_json, status, created_at |
| `memory_items` | id, tenant_id, principal_id, key, value_json, deleted_at, created_at, updated_at；unique(tenant_id, principal_id, key) |
| `audit_logs` | id, tenant_id, principal_id, action, resource_type, resource_id, detail_json, created_at |
| `agent_profiles` | id, tenant_id, name, description, system_prompt, model_config, tool_allowlist, budget_json, status；unique(tenant_id, name) |
| `schedules` / `schedule_runs` | 见 §3.13 / §3.14 |

## 4. 租户隔离

MySQL 8.0 **不支持行级安全（RLS）**，租户隔离改为三层强制：

- 所有租户业务表包含 `tenant_id`，且主键、唯一约束、外键都带 `tenant_id` 组成复合键，从结构上防止跨租户引用。
- Repository 层强制注入 tenant 谓词：所有查询/更新必须带 `tenant_id = :tenant_id`，由统一的 repository 基类封装，禁止业务代码手写裸 SQL。
- 静态检查 + 集成测试兜底：CI 扫描 repository 之外的 SQL；测试套件包含跨租户 IDOR 用例。

- API 从认证上下文注入 tenant，不接受客户端指定。
- Worker 在 activity 上下文中携带 tenant，并传给 repository。
- 跨租户引用由复合外键和唯一约束防止。
- Temporal 持久化库不存放业务租户数据；workflow ID 必须包含 tenant 前缀，`execution_id` 使用不可猜测的 UUID。

## 5. 数据保留

默认建议：

- 事件、审计、幂等记录：180 天。
- 执行和步骤元数据：365 天。
- 产物：按工作区配额和租户策略，默认 90 天。
- Redis Stream：24 小时，仅作为实时缓存。

删除任务必须按 tenant → execution → artifacts → events/outbox 顺序执行，并保留必要的审计摘要。

## 6. 迁移原则

- 使用 Alembic 管理业务库 `agent_platform`。
- Temporal 自行管理其持久化库，不用 Alembic 修改其内部表。
- 新增字段先允许 null，回填后再加约束。
- 事件 payload 始终带 `schema_version`，不原地改变旧事件语义。
- 大表分区按时间评估；首期不提前分区，除非事件量实测需要。
