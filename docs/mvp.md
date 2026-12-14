# Cloud Agent MVP 技术文档（P1）

> 范围：第 1 期 MVP。目标是用最小功能验证"云端 durable Agent"端到端闭环：创建执行 → 单 Agent 循环 → 调用远程 MCP 工具 → SSE 流式事件 → 人工输入 → 结果。
> 技术栈：Temporal（Python SDK）+ MySQL 8.0 + Redis 7 + MinIO + FastAPI。详见 [ADR-0007](adr/0007-temporal-mysql-kernel.md)。

## 1. 目标与范围

### 1.1 MVP 目标

1. 一次执行可跨 Worker 重启恢复，已完成 activity 不重跑。
2. 单个 Agent 能调用至少一个真实远程 MCP Server 完成任务。
3. 前端通过 SSE 实时看到阶段、计划、任务、工具调用与结果，断线可重放。
4. 支持人工输入（HITL）、暂停、恢复、取消。
5. 具备请求幂等、稳定 workflow ID、activity 幂等账本。
6. 具备最小上下文治理，避免 20+ 步工具循环直接爆窗。

### 1.2 MVP 非目标

- Local Connector（本地文件/浏览器/桌面）——第 2 期，MVP 只预留 `Device Gateway` 接口位。
- DAG 多 Agent 并发——第 2 期。
- Skill 系统——第 3 期。
- 长期记忆 / 语义召回——第 3 期。
- cron 调度、补跑——第 3 期。
- 多租户计费、可视化编辑器、跨区域——后续。

## 2. 系统架构

```text
Client (Web)
   │ POST /v1/executions, GET /v1/executions/{id}/events (SSE)
   ▼
Control API (FastAPI) ──────────────► MySQL (agent_platform)
   │  start/signal/cancel                 ▲
   ▼                                      │
Temporal Client ──► Temporal Server ──────┘ (temporal / temporal_visibility)
                         ▲
                         │ task queue: agent-root
                   Durable Worker (Python)
                         │
             ┌───────────┼────────────┐
             ▼           ▼            ▼
        LLM Provider  MCP Gateway   Object Storage
                         │
                    Remote MCP Server
```

组件（MVP 子集）：
- **Control API**：鉴权、创建/查询执行、SSE、输入、pause/resume/cancel。
- **Dispatcher**：补投 `workflow_dispatches`，以稳定 ID 启动 Temporal Workflow。
- **Worker**：注册 Root Workflow 与 activities。
- **Temporal**：持久化历史、task queue、signal、timer。
- **MySQL**：业务库；**Redis**：事件 fan-out；**MinIO**：工具大输出/产物。
- **MCP Gateway**：最小实现——注册、`list_tools`、`call_tool`、超时/重试、结果截断。

## 3. 核心流程

### 3.1 创建与执行

```text
POST /v1/executions
  -> 事务写 execution + idempotency_records + workflow_dispatches(PENDING)
  -> 202 {execution_id, status: PENDING}

Dispatcher
  -> claim dispatch (FOR UPDATE SKIP LOCKED)
  -> Temporal client.start_workflow(
        RootWorkflow.run, input,
        id=f"exec:{tenant}:{execution_id}",
        task_queue="agent-root",
        id_reuse_policy=REJECT_DUPLICATE)

RootWorkflow
  -> activity.understand()        # 需求理解，落库
  -> activity.plan()              # 生成步骤计划，落库
  -> loop:
       -> activity.llm_call()     # 调 LLM，可能返回 tool_call
       -> activity.mcp_call()     # 调 MCP 工具
       -> activity.append_event() # 写 events + outbox
       -> 若需人工输入：await wait_condition(收到 user_input 或超时)
  -> activity.aggregate()         # 汇总
  -> activity.append_event(agent_done)
  -> 业务状态 SUCCEEDED
```

### 3.2 暂停 / 恢复 / 取消

- **暂停**：API 发 `pause` signal；Root 在当前 activity 结束后 `await workflow.wait_condition(lambda: self._resumed)`，等待不占 Worker。
- **恢复**：API 发 `resume` signal；工作流从等待点继续，不重跑已完成 activity。
- **取消**：API 调 `handle.cancel()`；activity 在超时/心跳边界停止；业务状态 CANCELLING → CANCELLED。
- **输入**：API 发 `user_input` signal，`wait_condition` 命中后校验并继续。

### 3.3 崩溃恢复

- Worker kill -9 后，Temporal 重放历史；已完成 activity 直接返回持久化结果。
- 正在执行的 activity：若幂等记录已提交则复用；否则按 retry policy 重试；不可安全重试则 `NEEDS_ATTENTION`。

## 4. 数据模型（MVP 子集）

类型约定见 [data-model.md](data-model.md#1-数据库边界)：`uuid→char(36)`、`jsonb→json`、`timestamptz→datetime(6)`。

| 表 | 关键字段 |
|---|---|
| `tenants` | id, name, status, limits_json |
| `principals` | id, tenant_id, subject, roles(json) |
| `executions` | id, tenant_id, workspace_id, workflow_id(unique), workflow_version, application_version, status, prompt, input_json, max_duration_seconds, pause_requested_at, cancel_requested_at, last_event_seq, result_json, error_json, created_at, updated_at |
| `execution_steps` | id, tenant_id, execution_id, logical_step_id, step_type, status, attempt, input_hash, output_ref, output_summary, duration_ms, error_json；unique(execution_id, logical_step_id) |
| `events` | id(bigint auto_increment), tenant_id, execution_id, seq, type, schema_version, payload_json, trace_id, created_at；unique(execution_id, seq) |
| `outbox` | event_id(pk), published_at, attempts, last_error |
| `workflow_dispatches` | id, tenant_id, kind, aggregate_id, workflow_id, payload_json, status, claimed_at, submitted_at, attempts；unique(tenant_id, kind, aggregate_id, workflow_id) |
| `idempotency_records` | id, tenant_id, operation, idempotency_key, request_hash, status, response_ref, provider_request_id, expires_at；unique(tenant_id, operation, idempotency_key) |
| `approvals` | id, tenant_id, execution_id, step_id, status, question, input_schema, response_json, expires_at, consumed_at |
| `mcp_servers` | id, tenant_id, name, endpoint, transport, auth_secret_ref, health, capabilities_json |
| `mcp_tools` | server_id, tool_name, namespaced_name, input_schema, output_schema, risk_level, fingerprint, enabled, last_seen_at |
| `tool_invocations` | id, tenant_id, execution_id, step_id, server_id, tool_name, risk_level, status, input_hash, input_redacted, output_summary, duration_ms, error_json |
| `artifacts` | id, tenant_id, execution_id, object_key, file_name, mime_type, size_bytes, sha256, metadata_json |

## 5. API 契约（MVP）

| 方法 | 路径 | 作用 |
|---|---|---|
| POST | `/v1/executions` | 创建执行（`Idempotency-Key`），返回 202 |
| GET | `/v1/executions/{id}` | 查询状态、阶段、事件水位、结果 |
| GET | `/v1/executions/{id}/steps` | 查询步骤 |
| GET | `/v1/executions/{id}/events` | SSE 事件流（`Last-Event-ID` 重放） |
| POST | `/v1/executions/{id}/input` | 提交人工输入（`message_id` 去重） |
| POST | `/v1/executions/{id}/pause` | 暂停（幂等） |
| POST | `/v1/executions/{id}/resume` | 恢复 |
| POST | `/v1/executions/{id}/cancel` | 取消 |
| POST | `/v1/mcp-servers` | 注册远程 MCP Server |
| GET | `/v1/tools` | 当前租户可用工具目录 |

错误模型沿用 [api-contract.md](api-contract.md#2-错误模型)。

## 6. 事件协议（MVP）

沿用 [event-protocol.md](event-protocol.md) 的事件信封。MVP 必须实现：

- 阶段：`phase_update`、`thinking`
- 计划：`plan_start`、`plan_item`、`plan_end`
- 任务：`task_start`、`task_end`（MVP 阶段级推送，不做 token 级 `task_chunk`）
- 工具：`tool_call_start`、`tool_call_end`、`tool_policy_denied`
- 人工输入：`need_user_input`、`user_input_received`
- 产物/终态：`artifact_ready`、`agent_done`、`error`
- 重放：`replay`、`replay_done`

写入规则：`append_event` 在同一事务写 `events` + `outbox` + 更新 `executions.last_event_seq`。Relay 用 `FOR UPDATE SKIP LOCKED` 发布到 Redis；SSE 先 MySQL 重放再 Redis 实时。

## 7. MCP 集成（MVP）

1. 注册：`POST /v1/mcp-servers`，校验 endpoint（SSRF：禁止元数据地址/未授权内网），MVP 只支持 `streamable_http`。
2. 发现：连接后 `list_tools()`，落 `mcp_tools` 目录，计算 `fingerprint`（name+description+schema 稳定序列化 hash）。
3. 调用：`call_tool()`，带 `start_to_close_timeout`，`MCP_TIMEOUT` 可重试，schema 不匹配不重试。
4. 截断：输出超过阈值转存 MinIO，`events` 只放摘要与引用。
5. 信任：工具描述包 `<untrusted_tool>`、截断 400 字；工具输出视为不可信数据。

MVP 不做：resources/prompts、stdio、审批体系。MVP 只注册**只读工具**（`readOnly`/低风险）；写操作工具不注册，待审批体系上线后再开放。

## 8. 上下文治理（MVP 最小）

- **预算**：每次送模前估算 `system + history + tool schemas` token，`min(模型窗口×25%, 配置上限)`。
- **历史裁剪**：超预算从最早消息移除（滑动窗口）。
- **工具结果治理**：超过阈值的结果转存 MinIO，上下文只保留摘要 + 引用。
- **计费透明**：tool schema 也计入预算，不是免费的。
- MVP 不做自动摘要压缩（第 3 期补）。

## 9. 幂等与恢复

- 请求幂等：`(tenant_id, operation, idempotency_key)` 唯一；同 key 不同请求摘要返回 409。
- 工作流幂等：稳定 `workflow_id` + `REJECT_DUPLICATE`。
- Activity 幂等：`idempotency_records` 查询 → 执行 → 落库；外部成功未入库时标记 `RESULT_UNKNOWN`，人工介入。
- 事件幂等：`(execution_id, seq)` 唯一；SSE 按 seq 去重。

## 10. 部署（Docker Compose）

```text
agent-api
agent-dispatcher
agent-worker
agent-mcp-gateway
agent-event-relay
temporal
temporal-ui
mysql
redis
minio
otel-collector
reverse-proxy
```

启动顺序：MySQL 健康 → Alembic 迁移 → Temporal Server → Redis/MinIO/OTel → Dispatcher → Worker → MCP Gateway → Relay → API。

环境变量：`DATABASE_URL`（MySQL）、`TEMPORAL_ADDRESS`、`TEMPORAL_NAMESPACE`、`REDIS_URL`、`OBJECT_STORE_*`、`OIDC_*`、`LLM_BASE_URL/API_KEY`、`OTEL_EXPORTER_OTLP_ENDPOINT`。真实值走 secret 注入。

## 11. 验收

### 11.1 演示场景

1. 注册一个远程 MCP Server（提供 `echo` 或 `search`）。
2. `POST /v1/executions`，prompt="用工具查询 X 并总结"。
3. SSE 依次收到 `phase_update`、`plan_*`、`task_*`、`tool_call_start/end`、`agent_done`。
4. 查询执行结果为 SUCCEEDED。

### 11.2 崩溃与恢复

1. 执行到第 2 个 MCP 调用前 `kill -9` Worker。
2. 重启 Worker。
3. 已完成 activity 不重跑；MCP 调用按幂等/重试继续；最终 SUCCEEDED。

### 11.3 人工输入

1. 触发 `need_user_input`。
2. Worker 停止 10 分钟后重启，执行仍在等待。
3. `POST /input` 后从等待点继续，不重新规划、不重跑已完成工具。

### 11.4 暂停/取消

- pause 后进入 PAUSED，resume 从等待点继续。
- cancel 后子 activity 在边界停止，业务 CANCELLED。

## 12. 风险与后续

| 风险 | 对策 |
|---|---|
| Temporal 确定性违规导致回放失败 | CI 加确定性静态检查；`datetime.now/random/requests` 禁止进入 workflow |
| MCP 工具输出过大撑爆上下文 | 强制截断 + MinIO 转存 |
| 工具投毒（描述/schema 变更） | fingerprint 变更要求重新确认 |
| MySQL 无 RLS | repository 强制 tenant 谓词 + 跨租户测试 |
| 本地能力缺口 | 第 2 期 Local Connector 接入 hzb_qoder |

## 13. 与 hzb_qoder 的衔接（预留）

MVP 只预留接口位，不实现：
- `Device Gateway` 作为 MCP Gateway 的一个上游，未来把 `mcp:device:{device_id}:{tool}` 路由到本地 Connector。
- 事件 schema 与 hzb_qoder 对齐，使桌面 UI 可渲染云端执行。
- 人工输入/审批协议统一，支持"云端发起、本地确认"。

## 14. P1 任务拆解（WBS）

| 周 | 任务 | 产出 |
|---|---|---|
| W1 | 仓库骨架、Compose（Temporal/MySQL/Redis/MinIO）、Alembic、健康检查 | 本地可启动的全栈环境 |
| W2 | 认证与租户上下文、`POST /v1/executions`、Dispatcher、Temporal Client 接入、空 Root Workflow | 执行记录可创建并被 Temporal 领取 |
| W3 | LLM activity、单 Agent 工具循环、上下文预算与历史裁剪 | 能多步调 LLM/工具 |
| W4 | MCP Gateway（register/list/call）、事件 outbox + relay、SSE 重放 | 真实 MCP 调用 + 实时事件流 |
| W5 | HITL signal、pause/resume/cancel、幂等账本、错误模型 | 可暂停/输入/取消，幂等生效 |
| W6 | 崩溃恢复测试、可观测、验收 demo、文档收口 | 通过第 11 节验收 |

## 15. 附录 A：关键 DDL（MySQL 8.0）

> 仅列核心表；其余见 [data-model.md](data-model.md)。统一 `utf8mb4` + `InnoDB`。

```sql
CREATE TABLE executions (
  id char(36) NOT NULL PRIMARY KEY,
  tenant_id char(36) NOT NULL,
  workspace_id char(36) NULL,
  workflow_id varchar(255) NOT NULL,
  workflow_version varchar(64) NOT NULL,
  application_version varchar(64) NOT NULL,
  status varchar(32) NOT NULL,
  prompt mediumtext NOT NULL,
  input_json json NULL,
  agent_profile_id char(36) NULL,
  max_duration_seconds int NOT NULL DEFAULT 2592000,
  pause_requested_at datetime(6) NULL,
  cancel_requested_at datetime(6) NULL,
  started_at datetime(6) NULL,
  finished_at datetime(6) NULL,
  last_event_seq bigint NOT NULL DEFAULT 0,
  result_json json NULL,
  error_json json NULL,
  created_at datetime(6) NOT NULL,
  updated_at datetime(6) NOT NULL,
  UNIQUE KEY uk_exec_wf (tenant_id, workflow_id),
  KEY idx_exec_tenant_created (tenant_id, created_at),
  KEY idx_exec_status_updated (status, updated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE execution_steps (
  id char(36) NOT NULL PRIMARY KEY,
  tenant_id char(36) NOT NULL,
  execution_id char(36) NOT NULL,
  logical_step_id varchar(255) NOT NULL,
  step_type varchar(32) NOT NULL,
  status varchar(32) NOT NULL,
  attempt int NOT NULL DEFAULT 0,
  input_hash char(64) NULL,
  output_ref varchar(512) NULL,
  output_summary json NULL,
  duration_ms int NULL,
  error_json json NULL,
  created_at datetime(6) NOT NULL,
  updated_at datetime(6) NOT NULL,
  UNIQUE KEY uk_step_logical (execution_id, logical_step_id),
  KEY idx_step_exec (execution_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE events (
  id bigint NOT NULL AUTO_INCREMENT PRIMARY KEY,
  tenant_id char(36) NOT NULL,
  execution_id char(36) NOT NULL,
  seq bigint NOT NULL,
  type varchar(64) NOT NULL,
  schema_version int NOT NULL,
  payload_json json NOT NULL,
  trace_id char(32) NULL,
  created_at datetime(6) NOT NULL,
  UNIQUE KEY uk_event_seq (execution_id, seq),
  KEY idx_event_exec_id (execution_id, id),
  KEY idx_event_created (created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE outbox (
  event_id bigint NOT NULL PRIMARY KEY,
  published_at datetime(6) NULL,
  attempts int NOT NULL DEFAULT 0,
  last_error varchar(1024) NULL,
  KEY idx_outbox_unpublished (published_at, event_id),
  CONSTRAINT fk_outbox_event FOREIGN KEY (event_id) REFERENCES events(id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE workflow_dispatches (
  id char(36) NOT NULL PRIMARY KEY,
  tenant_id char(36) NOT NULL,
  kind varchar(32) NOT NULL,
  aggregate_id char(36) NOT NULL,
  workflow_id varchar(255) NOT NULL,
  payload_json json NULL,
  status varchar(32) NOT NULL,
  cancel_requested_at datetime(6) NULL,
  claimed_at datetime(6) NULL,
  submitted_at datetime(6) NULL,
  attempts int NOT NULL DEFAULT 0,
  last_error varchar(1024) NULL,
  created_at datetime(6) NOT NULL,
  UNIQUE KEY uk_dispatch (tenant_id, kind, aggregate_id, workflow_id),
  KEY idx_dispatch_claim (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE idempotency_records (
  id char(36) NOT NULL PRIMARY KEY,
  tenant_id char(36) NOT NULL,
  execution_id char(36) NULL,
  operation varchar(64) NOT NULL,
  idempotency_key varchar(255) NOT NULL,
  request_hash char(64) NOT NULL,
  status varchar(16) NOT NULL,
  response_ref varchar(512) NULL,
  provider_request_id varchar(255) NULL,
  expires_at datetime(6) NULL,
  created_at datetime(6) NOT NULL,
  UNIQUE KEY uk_idem (tenant_id, operation, idempotency_key)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE mcp_tools (
  server_id char(36) NOT NULL,
  tool_name varchar(128) NOT NULL,
  namespaced_name varchar(255) NOT NULL,
  input_schema json NULL,
  output_schema json NULL,
  risk_level varchar(16) NOT NULL DEFAULT 'medium',
  fingerprint char(64) NOT NULL,
  enabled tinyint(1) NOT NULL DEFAULT 1,
  last_seen_at datetime(6) NULL,
  PRIMARY KEY (server_id, tool_name),
  KEY idx_tool_ns (namespaced_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
```

## 16. 附录 B：Temporal 骨架（Python）

```python
from datetime import timedelta
from temporalio import workflow
from temporalio.common import RetryPolicy

with workflow.unsafe.imports_passed_through():
    # activities 定义在 app/activities.py，这里只导入，不重复声明
    from app.activities import understand, plan, llm_call, mcp_call, append_event, aggregate

@workflow.defn
class RootWorkflow:
    def __init__(self) -> None:
        self._resumed = True
        self._user_input = None

    @workflow.signal
    def pause(self) -> None: self._resumed = False

    @workflow.signal
    def resume(self) -> None: self._resumed = True

    @workflow.signal
    def user_input(self, value) -> None: self._user_input = value

    async def _checkpoint(self) -> None:
        # 每个安全边界检查暂停；等待期间不占 Worker 线程
        await workflow.wait_condition(lambda: self._resumed)

    @workflow.run
    async def run(self, inp: dict) -> dict:
        opts = dict(start_to_close_timeout=timedelta(minutes=5))
        await self._checkpoint()
        await workflow.execute_activity(understand, inp, **opts)
        await self._checkpoint()
        await workflow.execute_activity(plan, inp, **opts)

        for _ in range(inp.get("max_steps", 32)):
            await self._checkpoint()
            resp = await workflow.execute_activity(
                llm_call, inp,
                retry_policy=RetryPolicy(maximum_attempts=3),
                start_to_close_timeout=timedelta(minutes=5),
            )
            if resp.get("need_user_input"):
                self._user_input = None
                await workflow.wait_condition(lambda: self._user_input is not None,
                                              timeout=timedelta(days=7))
            if tool := resp.get("tool_call"):
                tool_result = await workflow.execute_activity(
                    mcp_call, tool,
                    start_to_close_timeout=timedelta(seconds=60),
                    heartbeat_timeout=timedelta(seconds=30),
                )
                await workflow.execute_activity(append_event, tool_result, **opts)
            if resp.get("done"):
                break

        return await workflow.execute_activity(aggregate, inp, **opts)
```

> 纪律：`run()` 内禁止 `datetime.now()`、`random`、`requests/httpx`、`os.environ`；时间/随机用 `workflow.now()/random()`，外部调用全部走 activity。

## 17. 附录 C：确定性静态检查（CI）

```bash
# 1) workflow 目录禁止非确定性/网络调用
if grep -rnE "datetime\.now|date\.today|random\.|os\.environ|requests\.|httpx\." \
   --include='*.py' runtime/workflows/; then
  echo "non-deterministic call in workflow"; exit 1
fi

# 2) 版本长度与 continue-as-new 提醒（超出事件阈值时）
# 3) 迁移只允许业务库，禁止改动 Temporal 持久化库
```

将上面脚本接入 CI，作为"确定性纪律"的硬门禁，而不是靠 review 自觉。