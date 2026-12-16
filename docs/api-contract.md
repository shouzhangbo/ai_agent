# API 契约

## 1. 通用约定

- Base path：`/v1`
- 认证：`Authorization: Bearer <token>`
- 租户：从 token claim 解析，不由请求体指定。
- 时间：RFC 3339 UTC。
- ID：UUID，外部展示可使用 ULID，但数据库主键推荐 UUID。
- JSON：UTF-8，未知字段默认拒绝，避免契约漂移。
- 幂等：创建执行、创建调度、输入、取消和恢复支持 `Idempotency-Key`。

## 2. 错误模型

```json
{
  "error": {
    "code": "EXECUTION_NOT_FOUND",
    "message": "Execution not found",
    "request_id": "req_01J...",
    "retryable": false,
    "details": {}
  }
}
```

状态码：

| 状态码 | 用途 |
|---:|---|
| 400 | 参数或 schema 错误 |
| 401 | 未认证 |
| 403 | 无权限或策略拒绝 |
| 404 | 资源不存在或不属于当前租户 |
| 409 | 状态冲突或幂等键复用但请求不同 |
| 422 | 业务输入无法理解 |
| 429 | 限流或配额不足 |
| 500 | 未预期内部错误 |
| 503 | Temporal、数据库或 MCP 网关暂不可用 |

## 3. Executions

### 3.1 创建执行

`POST /v1/executions`

Headers：

```text
Authorization: Bearer ...
Idempotency-Key: client-generated-unique-key
Content-Type: application/json
```

Body：

```json
{
  "workspace_id": "ws_...",
  "prompt": "分析附件并生成报告",
  "agent_profile_id": "ag_...",
  "input": {
    "attachments": [
      {
        "artifact_id": "art_...",
        "name": "data.csv"
      }
    ],
    "parameters": {
      "language": "zh-CN"
    }
  },
  "metadata": {
    "source": "web"
  },
  "max_duration_seconds": 2592000
}
```

Response `202`：

```json
{
  "execution": {
    "id": "exec_...",
    "status": "PENDING",
    "workflow_version": "agent-v1",
    "created_at": "2026-11-26T10:00:00Z"
  }
}
```

规则：

- `workspace_id` 必须属于当前租户。
- prompt 和附件大小受限。
- 租户并发和预算在提交前检查。
- 同一幂等键返回同一 execution。
- `202/PENDING` 表示业务记录和 dispatch 已持久化，不表示 Worker 已开始。Dispatcher 会可靠补投；客户端通过查询或 SSE 观察 QUEUED/RUNNING。

### 3.2 查询执行

`GET /v1/executions/{execution_id}`

返回状态、DAG 摘要、当前阶段、事件水位、结果和错误。不返回内部提示词、密钥或完整工具输出。

### 3.3 列表执行

`GET /v1/executions?status=RUNNING&workspace_id=...&limit=50&cursor=...`

按创建时间倒序，使用 opaque cursor。

### 3.4 查询步骤

`GET /v1/executions/{execution_id}/steps`

返回 step 逻辑 ID、状态、尝试次数、耗时和输出摘要。

### 3.5 查询任务

`GET /v1/executions/{execution_id}/tasks`

返回 DAG 节点、依赖、Agent、状态和结果摘要。

### 3.6 暂停

`POST /v1/executions/{execution_id}/pause`

Response `202`，状态为 PAUSING。重复调用返回当前状态，不报冲突。

### 3.7 恢复

`POST /v1/executions/{execution_id}/resume`

仅允许 PAUSED 或 NEEDS_ATTENTION。恢复从最后完成 step 继续。

Body 可选：

```json
{
  "reason": "user_resume"
}
```

### 3.8 取消

`POST /v1/executions/{execution_id}/cancel`

Body：

```json
{
  "reason": "user_cancelled",
  "cancel_children": true
}
```

响应 `202`。终态取消不产生新事件风暴。

### 3.9 重试失败执行

`POST /v1/executions/{execution_id}/retry`

默认创建新 execution，引用原执行和失败步骤。是否允许从原工作流 fork 由权限和运维策略决定。

### 3.10 提交人工输入

`POST /v1/executions/{execution_id}/input`

```json
{
  "approval_id": "apr_...",
  "message_id": "msg_...",
  "decision": "approve",
  "response": {
    "answer": "使用生产环境配置"
  }
}
```

`message_id` 用于去重：同一 `message_id` 重复提交返回 `duplicate`，不会重复唤醒工作流。审批过期（默认 7 天）后决策会被置为 `EXPIRED`，工作流按拒绝处理。

## 4. SSE 事件流

### 4.1 实时连接

`GET /v1/executions/{execution_id}/events`

Headers：

```text
Accept: text/event-stream
Last-Event-ID: 128
```

查询参数：

- `replay=true|false`，默认 true。
- `heartbeat_seconds`，默认 15，范围 5–60。

响应：

```text
event: task_update
id: 129
data: {"schemaVersion":1,"executionId":"exec_...","seq":129,"type":"task_update",...}

```

终态后发送 `agent_done` 并关闭。客户端断线不会取消工作流。

### 4.2 事件查询

`GET /v1/executions/{execution_id}/events?after_seq=128&limit=200`

用于非 SSE 客户端和重放校验。

## 5. Schedules

### 5.1 创建调度

`POST /v1/schedules`

```json
{
  "workspace_id": "ws_...",
  "name": "每日行业报告",
  "cron": "0 9 * * *",
  "timezone": "Asia/Shanghai",
  "agent_profile_id": "ag_...",
  "input_template": {
    "prompt": "生成 {date} 的行业报告"
  },
  "enabled": true
}
```

### 5.2 更新/暂停/恢复

- `PATCH /v1/schedules/{id}`
- `POST /v1/schedules/{id}/pause`
- `POST /v1/schedules/{id}/resume`
- `POST /v1/schedules/{id}/trigger`
- `POST /v1/schedules/{id}/backfill`（`start`/`end`/`limit`，按 occurrence 去重补跑）
- `GET /v1/schedules/{id}/runs`

`cron` 按 `timezone` 解释，内部统一存 UTC；补跑不会推进 `next_run_at`。

## 6. MCP 管理

### 6.1 注册 Server

`POST /v1/mcp-servers`

```json
{
  "name": "internal-tools",
  "endpoint": "https://mcp.internal.example/mcp",
  "transport": "streamable_http",
  "auth_secret_ref": "secret://mcp/internal-tools",
  "enabled": true
}
```

endpoint 必须通过 SSRF 策略校验，禁止访问元数据服务和未授权内网地址。`transport=stdio` 需显式开启 `MCP_ALLOW_STDIO`。

### 6.2 发现与健康

- `POST /v1/mcp-servers/{id}/discover`：拉取 `tools/list`，写入/更新工具目录、风险等级与 fingerprint；fingerprint 变化计入 drift。
- `GET /v1/mcp-servers/{id}/health`：返回 `healthy/unhealthy/unknown` 与最近发现信息。

### 6.3 工具目录

`GET /v1/tools?server_id=...`

只返回当前租户和当前主体有权使用的工具。

### 6.4 工具调用

普通用户不直接调用工具，必须通过执行和权限策略。内部调试接口：

`POST /v1/tools/{namespaced_name}/invoke`

仅 `operator` 角色可用，强制审计和幂等键。

## 7. Workspaces 与 Artifacts

- `POST /v1/workspaces`
- `GET /v1/workspaces/{id}`
- `POST /v1/executions/{id}/artifacts`（JSON + base64，写入对象存储并登记 `file` step）
- `GET /v1/executions/{id}/artifacts`
- `GET /v1/artifacts/{id}/download`
- `GET /v1/artifacts/{id}/preview`

下载接口不接收任意路径，只接受 artifact ID，并在服务端重新校验 tenant/execution/workspace 所有权。

## 8. Webhook

`POST /v1/webhooks/executions/{id}` 可用于外部输入，但必须：

- 验签。
- 防重放。
- 限流。
- 记录审计。
- 不直接信任 webhook 中的 tenant ID。

## 9. 认证与限流

- OIDC/JWT，短期 access token。
- API key 仅用于服务集成，绑定 tenant 和权限范围。
- 按 principal、tenant、IP 三个维度限流。
- SSE 连接数和每租户事件带宽受限。
- 控制接口使用独立 Temporal client，不启动 workflow consumer。

## 10. OpenAPI 与兼容

- OpenAPI 是 API 事实来源。
- `/v1` 内不删除字段；新增可选字段兼容。
- 不兼容变更升级 `/v2`。
- 所有写接口支持 request ID 和结构化审计。

## 11. 个人助理（/v1/assistant）

### 11.1 通知与偏好

- `GET /v1/assistant/notifications?status=&channel=&unread=&limit=`
- `GET /v1/assistant/notifications/unread-count`
- `POST /v1/assistant/notifications/{id}/read`
- `POST /v1/assistant/notifications/read-all`
- `POST /v1/assistant/notifications/{id}/retry`（按原渠道重试投递）
- `GET/PUT /v1/assistant/preferences`：`channels` 支持 `web`、`hzb_qoder`、`plugin:<name>`（如 `plugin:feishu`）；`channel_config` 中敏感字段只存引用（`env:NAME`/`settings:ATTR`），响应脱敏，PUT 回传 `***` 保留原值。

投递记录按渠道分行（`assistant_notifications`），单渠道失败不影响其他渠道。

### 11.2 反馈与评估闭环

- `POST /v1/assistant/feedback`：记录 `kind`（useful/noisy/incorrect/ignored）、目标（action/commitment/notification）与可选 `source_event_id`。
- `GET /v1/assistant/feedback`
- `GET /v1/assistant/feedback/summary?days=7`：按类型/目标/反馈统计。
- `GET /v1/assistant/evaluation?days=7`：评估报告与建议（降低日上限、降级到 L1、移除自动发送渠道）。
- `POST /v1/assistant/evaluation/apply`：把建议应用到偏好并写审计（`assistant.evaluation.apply`）。

### 11.3 连接能力（用户配置后显式开启）

- `GET/POST /v1/assistant/connections`：`kind`（email/calendar/github）、`provider`、`auth_type`、`secret_ref`、`config`、`enabled`。
- `GET/PATCH/DELETE /v1/assistant/connections/{id}`
- `POST /v1/assistant/connections/{id}/enable|disable|sync`
- 未配置不可启用，未启用不同步；邮箱（IMAP/OAuth）同步按 `cursor` 增量拉取，归一化为 `email` 事件入 `event_inbox`（source `email:{connection_id}`），按外部 `message-id` 去重；日历/GitHub 首期仅连接管理，同步 provider 预留。
- 审计：`connection.create/update/delete/enable/disable/sync`。


## 12. 事件保留与交接回滚（2026-12-16）

- `GET /v1/executions/{id}/events` 与 SSE 传入的 `after_seq` 小于 `events_pruned_seq` 时返回 `410`（`events expired`），客户端需从最新游标重新拉取。
- `POST /v1/handoffs/{handoff_id}/ack` 支持 `package_sha256`；不匹配返回 `PACKAGE_HASH_MISMATCH`。
- `POST /v1/handoffs/{handoff_id}/rollback`：仅已接受的交接可回滚，恢复到 `from_host/from_device_id` 并推进 host epoch。
