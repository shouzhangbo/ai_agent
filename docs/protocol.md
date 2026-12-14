# 云 + 本地对接协议契约 v1.0

> 机器可校验 schema、TS 类型与黄金 fixtures 见 [contracts/](../contracts/README.md)。

> 本文把 [local-connector.md](local-connector.md) 与 [cloud-local-runtime.md](cloud-local-runtime.md) 的消息和数据结构固化为可实现契约。
> 传输：`wss`，JSON，单条消息 ≤ 4MB；大对象走对象存储引用，不内联。

## 0. 评审记录（v0.1 → v1.0）

| 变更 | 原因 |
|---|---|
| 信封新增 `schemaVersion`、`messageId`、`epoch` | 统一版本、去重审计、栅栏令牌 |
| 补齐 `register/register_ack/heartbeat/heartbeat_ack/cancel_ack/error` payload | v0.1 只有类型名，无法实现 |
| 新增"重连与补传" | 断线后未确认调用必须可对账 |
| `tool_call` 增加 `toolFingerprint` | 调用时检测工具漂移 |
| 审批双向 + 指纹绑定 + `APPROVAL_STALE` | 防审批复用/参数漂移 |
| handoff 增加 `packageSha256`、拒绝回滚、`inflight` | 保证交接可验证、可回滚 |
| 修复版本兼容矛盾 | v0.1 的 `additionalProperties:false` 与"MINOR 增量"冲突 |
| 增加引用 scheme | 区分云端产物、本地文件、快照、记忆 |

## 1. 版本

- `protocolVersion`：`MAJOR.MINOR`，连接时协商。MINOR 只做**向后兼容的增量**（新增可选字段/消息）；MAJOR 变更需双方同时升级。
- `schemaVersion`：单个消息或包的 schema 版本，独立演进。

## 2. 传输与连接

- 连接：本地 Connector **出站** `wss`，设备令牌在 `Authorization` 头；可选 mTLS 后置。
- 编码：JSON（UTF-8），单条 ≤ 4MB。
- 心跳：默认 15s；连续 3 次未收到视为离线。
- 有序性：同一连接内有序；跨重连不保证有序，按 `messageId/requestId` 去重。
- 时钟：`ts` 为 UTC；握手消息允许 ±300s 偏差。

## 3. 信封

```json
{
  "schemaVersion": 1,
  "protocolVersion": "1.0",
  "type": "tool_call",
  "messageId": "msg_01J...",
  "requestId": "req_01J...",
  "executionId": "exec_01J...",
  "deviceId": "dev_01J...",
  "epoch": 3,
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "ts": "2026-12-09T10:00:00Z",
  "payload": {}
}
```

| 字段 | 说明 |
|---|---|
| schemaVersion | 消息 schema 版本 |
| protocolVersion | 协议版本 |
| type | 消息类型（§4） |
| messageId | 每条消息唯一，用于去重/审计 |
| requestId | 请求-响应关联；`tool_call/tool_result/approval/cancel` 必填 |
| executionId | 执行相关消息必填 |
| deviceId | 设备相关消息必填 |
| epoch | 执行相关**可变**消息必填（栅栏令牌） |
| traceId | 链路追踪，必填 |
| ts | UTC 时间 |
| payload | 按 type 定义 |

## 4. 消息类型

| type | 方向 | 说明 |
|---|---|---|
| `register` | local→cloud | 设备注册/重连 + 能力清单 + 未确认请求 |
| `register_ack` | cloud→local | 设备 ID、策略、版本协商、补传计划 |
| `heartbeat` | local→cloud | 心跳 + 在途请求 |
| `heartbeat_ack` | cloud→local | 心跳确认 |
| `tool_call` | cloud→local | 调用本地工具 |
| `tool_result` | local→cloud | 工具结果 |
| `approval_request` | local→cloud | 审批请求（含预览/指纹） |
| `approval_result` | 双向 | 审批结论 |
| `event` | local→cloud | 事件提议（云端分配 seq） |
| `cancel` | cloud→local | 取消在途调用 |
| `cancel_ack` | local→cloud | 取消处理结果 |
| `handoff_request` | 双向 | 交接请求 |
| `handoff_ack` | 双向 | 交接确认/拒绝 |
| `error` | 双向 | 协议级错误 |

## 5. 消息 payload

### 5.1 `register`

```json
{
  "deviceName": "hzb-mac",
  "os": "darwin",
  "connectorVersion": "1.2.0",
  "protocolVersion": "1.0",
  "tools": [
    { "name": "workspace-read", "readOnly": true, "requireApproval": false,
      "fingerprint": "sha256:...", "schemaHash": "sha256:..." }
  ],
  "pendingRequestIds": ["req_1", "req_2"]
}
```

### 5.2 `register_ack`

```json
{
  "deviceId": "dev_01J...",
  "agreedProtocolVersion": "1.0",
  "policy": {
    "allowedTools": ["workspace-read", "workspace-search"],
    "approvalMode": "local",
    "maxPayloadBytes": 4194304,
    "heartbeatSec": 15
  },
  "serverTime": "2026-12-09T10:00:00Z",
  "resume": [
    { "requestId": "req_1", "action": "resend_result" },
    { "requestId": "req_2", "action": "retry_call" }
  ]
}
```

`resume.action`：`resend_result`（本地有结果，重发 `tool_result`）｜`retry_call`（云端会重发 `tool_call`）｜`unknown`（转 `RESULT_UNKNOWN`）。

### 5.3 `heartbeat` / `heartbeat_ack`

```json
{ "activeRequestIds": ["req_3"], "load": 0.4 }
{ "serverTime": "2026-12-09T10:00:15Z" }
```

### 5.4 `tool_call`

```json
{
  "tool": "workspace-read",
  "toolFingerprint": "sha256:...",
  "args": { "path": "src/a.ts" },
  "deadlineMs": 30000,
  "idempotencyKey": "exec_1:task:x.tool:y"
}
```

> `epoch` 在信封；`tool` 为设备本地工具 id；`args` 必须匹配注册时的 `schemaHash`。

### 5.5 `tool_result`

```json
{
  "status": "ok|error|denied|timeout|cancelled",
  "summary": { "text": "..." },
  "truncated": false,
  "artifactRef": "art_...",
  "durationMs": 42,
  "error": { "code": "TOOL_ERROR", "message": "...", "retryable": false }
}
```

> 大输出必须转存并返回 `artifactRef`，`summary` 有界。

### 5.6 `approval_request` / `approval_result`

```json
{ "approvalId": "apr_...", "requestId": "req_...",
  "tool": "workspace-create", "toolFingerprint": "sha256:...",
  "preview": { "path": "src/a.ts", "diff": "..." },
  "expiresAt": "2026-12-09T10:05:00Z" }

{ "approvalId": "apr_...", "requestId": "req_...",
  "toolFingerprint": "sha256:...",
  "decision": "approve|deny", "reason": "user" }
```

> `approval_result.toolFingerprint` 必须等于 `approval_request.toolFingerprint`，否则 `APPROVAL_STALE`。审批只消费一次。

### 5.7 `event`

```json
{ "clientEventId": "evt_local_1", "eventType": "tool_call_start",
  "payload": { "tool": "workspace-read" } }
```

> `seq` 由云端 `append_event` 分配；本地只提议，云端按 `(executionId, clientEventId)` 去重。

### 5.8 `cancel` / `cancel_ack`

```json
{ "requestId": "req_...", "reason": "user_cancelled" }
{ "requestId": "req_...", "status": "cancelled|already_done|not_found" }
```

### 5.9 `handoff_request` / `handoff_ack`

```json
{ "fromHost": "local", "toHost": "cloud",
  "fromEpoch": 3, "toEpoch": 4,
  "packageRef": "s3://packages/exec_.../epoch-3.json",
  "packageSha256": "sha256:...",
  "quiesced": true, "inflight": [] }

{ "toEpoch": 4, "status": "accepted|rejected", "reason": null }
```

> 目标必须校验 `packageSha256`；`accepted` 后才允许 `epoch++`。`rejected` 时源宿主以原 `fromEpoch` 继续。

### 5.10 `error`

```json
{ "code": "EPOCH_MISMATCH", "message": "stale host", "retryable": false, "details": {} }
```

## 6. 重连与补传

1. Connector 重连后发 `register`，带 `pendingRequestIds`（本地 outbox 中未确认的请求）。
2. 云端对每个 pending 返回 `resume.action`：
   - `resend_result`：本地已执行完成，重发 `tool_result`；
   - `retry_call`：云端会以同一 `requestId` 重发 `tool_call`，本地按 `requestId` 去重；
   - `unknown`：无法确认 → `RESULT_UNKNOWN`，人工介入。
3. 云端对已收到结果但未落库的请求，按 `requestId` 幂等落库，不重复计费。

## 7. 审批

- 默认**本地审批**；只读工具可按云端策略自动放行。
- 审批可本地决定，也可上报云端 UI 决定；两条路径都写审计。
- 结果绑定 `approvalId + toolFingerprint`；参数漂移/工具停用直接拒绝，零副作用。
- 超时按任务配置：拒绝 / 转人工。

## 8. 交接

1. 源宿主到达安全边界，`quiesced=true`、`inflight=[]`。
2. 写 TaskPackage 到对象存储，计算 `packageSha256`。
3. 发 `handoff_request`。
4. 目标校验 sha256 与 schema，`accepted` 后 `epoch++` 成为宿主。
5. 源宿主进入 `SUSPENDED/DELEGATED`，拒绝旧 `epoch` 消息。
6. 目标拒绝则源宿主以原 epoch 继续，交接标记 `rejected`。

## 9. TaskPackage Schema

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "$id": "https://ai-agent/protocol/task-package/v1",
  "title": "TaskPackage",
  "type": "object",
  "additionalProperties": false,
  "required": ["schemaVersion", "executionId", "epoch", "goal", "plan", "progress", "context"],
  "properties": {
    "schemaVersion": { "const": 1 },
    "executionId": { "type": "string", "maxLength": 64 },
    "traceId": { "type": "string", "maxLength": 64 },
    "epoch": { "type": "integer", "minimum": 1 },
    "createdAt": { "type": "string", "format": "date-time" },
    "producer": {
      "type": "object",
      "properties": {
        "hostType": { "enum": ["cloud", "local"] },
        "deviceId": { "type": "string" },
        "connectorVersion": { "type": "string" }
      }
    },
    "goal": { "type": "string", "maxLength": 20000 },
    "constraints": { "type": "array", "items": { "type": "string" }, "maxItems": 100 },
    "acceptance": { "type": "array", "items": { "type": "string" }, "maxItems": 200 },
    "plan": { "type": "object" },
    "progress": {
      "type": "object",
      "required": ["completed"],
      "properties": {
        "completed": { "type": "array", "items": { "type": "string" } },
        "current": { "type": ["string", "null"] },
        "evidence": {
          "type": "array",
          "items": {
            "type": "object",
            "required": ["step", "ref", "refType"],
            "properties": {
              "step": { "type": "string" },
              "ref": { "type": "string" },
              "refType": { "enum": ["artifact", "local", "snapshot", "memory"] },
              "fetchable": { "type": "boolean" }
            }
          }
        }
      }
    },
    "context": {
      "type": "object",
      "properties": {
        "systemPromptRef": { "type": "string" },
        "taskStateRef": { "type": "string" },
        "historySummaryRef": { "type": "string" },
        "window": { "type": "integer", "minimum": 0 },
        "tokenUsage": {
          "type": "object",
          "properties": {
            "used": { "type": "integer", "minimum": 0 },
            "left": { "type": "integer", "minimum": 0 }
          }
        }
      }
    },
    "memoryRefs": { "type": "array", "items": { "type": "string" } },
    "artifactRefs": { "type": "array", "items": { "type": "string" } },
    "approvals": {
      "type": "array",
      "items": {
        "type": "object",
        "required": ["approvalId", "status"],
        "properties": {
          "approvalId": { "type": "string" },
          "status": { "enum": ["approved", "denied", "expired"] },
          "toolFingerprint": { "type": "string" }
        }
      }
    }
  }
}
```

约束：`context` 只放引用，不放原始历史；`artifactRefs` 只放引用，不放 blob。

## 10. 引用 scheme

| 前缀 | 含义 | 跨边界可读 |
|---|---|---|
| `art:` | 云端对象存储产物 | 是（签名 URL） |
| `s3:` | 共享桶对象（如 TaskPackage） | 是（签名 URL） |
| `snap:` | 上下文快照 | 是（授权后） |
| `sum:` | 历史摘要 | 是 |
| `mem:` | 记忆条目 | 授权后只读 |
| `local:` | 本地文件/工作区 | **默认否**，需授权上传 |

## 11. 错误码

| code | 含义 | retryable |
|---|---|---|
| `PROTOCOL_VERSION_UNSUPPORTED` | 协议版本不兼容 | 否 |
| `SCHEMA_VERSION_UNSUPPORTED` | 包 schema 版本不支持 | 否 |
| `DEVICE_REVOKED` | 设备已吊销 | 否 |
| `DEVICE_OFFLINE` | 设备离线 | 是 |
| `TOOL_NOT_ALLOWED` | 工具不在白名单 | 否 |
| `TOOL_SCHEMA_MISMATCH` | 参数不匹配 schema | 否 |
| `TOOL_FINGERPRINT_CHANGED` | 工具定义漂移 | 否（需重确认） |
| `APPROVAL_DENIED` | 审批拒绝 | 否 |
| `APPROVAL_TIMEOUT` | 审批超时 | 视策略 |
| `APPROVAL_STALE` | 审批指纹失效 | 否 |
| `DEADLINE_EXCEEDED` | 超过 deadline | 视工具 |
| `EPOCH_MISMATCH` | 非当前宿主 | 否 |
| `PAYLOAD_TOO_LARGE` | 超过 4MB | 否 |
| `RATE_LIMITED` | 限流 | 是 |
| `RESULT_UNKNOWN` | 结果未知 | 否（人工） |
| `INTERNAL` | 内部错误 | 视情况 |

## 12. 幂等与重试

| 场景 | 幂等键 | 规则 |
|---|---|---|
| `tool_call` | `requestId` | 本地去重，已完成后直接回结果 |
| `handoff` | `executionId + epoch` | 目标重复导入只生效一次 |
| `event` | `executionId + clientEventId` | 云端去重，`seq` 云端分配 |
| `approval` | `approvalId` | 只消费一次 |

所有重试使用同一 `requestId`；`attempt` 由发送方维护，不作为幂等键。

## 13. 版本兼容

- 信封/消息：MINOR 只新增可选字段/消息；接收方忽略未知可选字段；MINOR 内不得新增必填字段。
- TaskPackage：`additionalProperties:false`，**任何字段变化都必须 bump `schemaVersion`**；不支持则 `SCHEMA_VERSION_UNSUPPORTED`。
- MAJOR：`register` 时协商；不支持则 `PROTOCOL_VERSION_UNSUPPORTED` 并拒绝连接。

## 14. 安全

- 设备令牌在连接握手校验；设备吊销即断连。
- `args` 按注册 `schemaHash` 校验；`toolFingerprint` 不符即 `TOOL_FINGERPRINT_CHANGED`。
- 审批绑定指纹；参数漂移零副作用。
- 路径/敏感文件在本地强制校验；云端不信任本地返回的描述。
- 消息大小/速率限制；审计不含正文与凭据。
- 大对象走对象存储，不内联；`local:` 引用默认不可跨边界。

## 15. 示例

```json
// cloud -> local: 调用
{ "schemaVersion": 1, "protocolVersion": "1.0", "type": "tool_call",
  "messageId": "msg_1", "requestId": "req_1", "executionId": "exec_1",
  "deviceId": "dev_1", "epoch": 1, "traceId": "t1", "ts": "2026-12-09T10:00:00Z",
  "payload": { "tool": "workspace-read", "toolFingerprint": "sha256:...",
               "args": { "path": "README.md" }, "deadlineMs": 10000,
               "idempotencyKey": "exec_1:step_1" } }

// local -> cloud: 结果
{ "schemaVersion": 1, "protocolVersion": "1.0", "type": "tool_result",
  "messageId": "msg_2", "requestId": "req_1", "executionId": "exec_1",
  "deviceId": "dev_1", "epoch": 1, "traceId": "t1", "ts": "2026-12-09T10:00:01Z",
  "payload": { "status": "ok", "summary": { "chars": 1200 },
               "truncated": false, "durationMs": 35 } }
```