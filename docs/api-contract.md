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
| 503 | DBOS、数据库或 MCP 网关暂不可用 |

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

`message_id` 用于去重。非法决策或 schema 不匹配返回 422。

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
- `GET /v1/schedules/{id}/runs`

手动触发需要 occurrence key，可由 API 生成并返回。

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

endpoint 必须通过 SSRF 策略校验，禁止访问元数据服务和未授权内网地址。

### 6.2 工具目录

`GET /v1/tools?server_id=...`

只返回当前租户和当前主体有权使用的工具。

### 6.3 工具调用

普通用户不直接调用工具，必须通过执行和权限策略。内部调试接口：

`POST /v1/tools/{namespaced_name}/invoke`

仅 `operator` 角色可用，强制审计和幂等键。

### 6.4 能力、Skill 与 Plugin 管理

统一能力目录以 `GET /v1/capabilities?source=mcp|builtin|skill|plugin` 查询；`GET /v1/tools` 保留为 `source in (mcp,builtin)` 的别名。

- `POST /v1/skills`、`GET /v1/skills/{id}`、`POST /v1/skills/{id}/versions`、`POST /v1/skills/{id}/versions/{version}/publish`
- `PATCH /v1/agent-profiles/{id}/capabilities`：按 profile 授予或拒绝能力（精确 ID 或 pattern）
- `POST /v1/plugins`（登记 manifest）、`POST /v1/plugins/{id}/versions`、`POST /v1/plugins/{id}/install`
- `POST /v1/plugins/installations/{id}/enable`、`POST /v1/plugins/installations/{id}/disable`

权限与约束：skill/plugin 的登记与发布需 `admin`；install/upgrade 校验签名与 `requires` 声明并写审计；外部 provider 声明的权限需二次审批。已发布版本不可变，执行只引用固化版本。

## 7. Workspaces 与 Artifacts

- `POST /v1/workspaces`
- `GET /v1/workspaces/{id}`
- `POST /v1/artifacts`：上传附件。`multipart/form-data` 或先创建 `pending` 记录再返回预签名 PUT；完成后服务端校验大小、类型与 sha256，状态置 `ready`
- `GET /v1/executions/{id}/artifacts`
- `GET /v1/artifacts/{id}/download`
- `GET /v1/artifacts/{id}/preview`

`POST /v1/executions` 的 `artifact_id` 只能引用 `status=ready` 且属于同一租户工作区的产物，`pending/failed` 一律 422。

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
- 控制接口使用独立 DBOS client，不启动 workflow consumer。

## 10. OpenAPI 与兼容

- OpenAPI 是 API 事实来源。
- `/v1` 内不删除字段；新增可选字段兼容。
- 不兼容变更升级 `/v2`。
- 所有写接口支持 request ID 和结构化审计。
