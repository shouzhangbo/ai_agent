# 云 + 本地 Agent 对接规范（Local Connector）

> 本地执行体：hzb_qoder。云端编排体：本项目（ai_agent）。
> 目标：云端负责"长时、可靠、多租户、可编排"，本地负责"用户上下文、本地能力、隐私数据"；两者拼成一条完整的执行链。

## 1. 分工

| 层 | 云端 ai_agent | 本地 hzb_qoder |
|---|---|---|
| 编排 | Temporal Root Workflow / DAG | 不承担跨会话长时编排 |
| LLM | 云端托管模型 | 可选本地模型 |
| 工具 | 远程 MCP、共享工具 | 本地文件/浏览器/Shell/终端/产物/Skill |
| 审批 | 云端策略 + 展示 | **本地预览 + 指纹 + 桌面确认** |
| 事件 | MySQL 事件事实来源 | 本地事件镜像 / 消费云端 SSE |
| 数据 | 元数据、摘要、跨设备产物 | 原始文件、登录态、本地工作区 |

**一句话**：云端是"大脑 + 账本"，本地是"手脚 + 用户上下文"。

## 2. 拓扑

```text
Cloud Root Workflow
   │ activity: local_tool_call(device, tool, args)
   ▼
Device Gateway ─── wss(出站) ─── Local Connector (hzb_qoder)
   │                                   │
   │                         policy / path / approval
   ▼                                   ▼
MySQL(本地调用账本)              本地工具执行器
```

- Connector **只出站**，本地不开入站端口（NAT 友好）。
- 云端把每台设备视为一个受限工具提供方，由 Device Gateway 路由。
- 本地工具执行复用 hzb_qoder 现有实现，不重复实现。

## 3. 设备配对与能力注册

1. 用户在桌面登录后发起配对，云端返回短期配对码。
2. Connector 用配对码换取设备令牌，存 OS Keychain；连接携带令牌。
3. Connector 连接后上报能力清单：工具 id、`readOnly`、`requireApproval`、schema 指纹、操作系统、版本。
4. 云端落 `devices` / `device_tools`；工具 **指纹变更必须重新确认**（防工具投毒）。
5. 心跳维持在线状态；离线设备不接受新调用。

## 4. 本地工具映射

命名：`local:{device_id}:{tool}`。分组与云端策略：

| 分组 | 本地工具（hzb_qoder） | 读/写 | 审批 |
|---|---|---|---|
| 工作区读 | `workspace-list/read/search` | 只读 | 否 |
| 工作区写 | `workspace-create/mkdir/replace/replace-batch/move/delete` | 写 | **是**（删除进 `.agent-trash`） |
| 浏览器 | `browser-open/observe/screenshot/scroll/wait/back/reload`（读）、`browser-click/type`（写） | 混合 | 写操作审批 |
| 编码 | `shell-exec`(只读白名单)、`shell-run`、`shell-script`、`apply-patch`、`run-checks`、`install-dependencies`、`detect-project`、`code-search`、`repo-rules`、`update-plan` | 混合 | 写/执行审批 |
| 终端 | `terminal-start/read/write/stop` | 混合 | start/write/stop 审批 |
| 产物 | `artifact-create` | 写 | 是 |
| 外网取料 | `deepseek-search`、`deepseek-fetch`、原生 `web_search` | 只读 | 否（计费） |
| 资料整理 | `prepare-outline`、`save-draft` | 混合 | save 审批 |
| Skill 脚本 | `skill__{skillId}__{scriptId}` | 写 | 是（无 OS 沙箱，需明示风险） |
| 子 Agent | `researcher` / `workspace-reader` / `draft-writer` | 只读 | 否 |

> 子 Agent 是本地实现细节；云端只认叶子工具证据，`agent-*` 包装调用不算完成证据。

## 5. 协议消息（wss，JSON）

统一信封：`{ type, requestId, executionId, stepId, deviceId, traceId, ... }`。

```json
{ "type": "tool_call", "requestId": "req_...", "executionId": "exec_...",
  "stepId": "task:x.tool:y", "tool": "workspace-read",
  "args": {"path": "src/a.ts"}, "deadlineMs": 30000, "idempotencyKey": "..." }

{ "type": "tool_result", "requestId": "req_...",
  "status": "ok|error|denied|timeout", "summary": {...},
  "artifactRef": "art_...", "error": {"code": "...", "message": "..."} }

{ "type": "approval_request", "requestId": "req_...", "preview": {...}, "fingerprint": "..." }
{ "type": "approval_result", "requestId": "req_...", "decision": "approve|deny" }

{ "type": "event", "event": { "type": "tool_call_start", "payload": {...} } }
{ "type": "cancel", "requestId": "req_..." }
{ "type": "heartbeat", "ts": "..." }
```

约束：单条消息 ≤ 4MB；大结果转存本地后传 `artifactRef` + 摘要；所有时间用 UTC。完整契约见 [protocol.md](protocol.md)。

## 6. 持久化与恢复（关键）

云端把一次本地调用建模为 **activity + 本地调用账本**：

1. Workflow 调 `local_tool_call` activity，生成稳定 `request_id` 与幂等键。
2. activity 经 Device Gateway 下发 `tool_call`，**heartbeat** 保活。
3. 本地 Connector：
   - 先查本地 `request_id` 去重（已完成后直接回结果）；
   - 执行工具，结果写本地 outbox；
   - 回传 `tool_result`。
4. 云端在事务中写 `local_invocations` + `idempotency_records`。
5. 崩溃/断连：
   - activity heartbeat 超时 → 重试；
   - 设备重连后，Connector 补传本地 outbox 中未确认结果；
   - 仍无法确认则 `NEEDS_ATTENTION`，不盲目重复副作用。

**幂等边界**：云端账本保证"业务效果一次"，本地 `request_id` 去重保证"同一请求不重复执行"。两者缺一不可。

## 7. 审批

- **审批默认在本地（已定）**：有副作用工具由桌面弹出预览（复用 hzb_qoder 的 preview + fingerprint + `verifyBeforeResume`）。
- 审批逐字绑定：工具 id + 参数 + 指纹；参数漂移或工具停用直接拒绝，零副作用。
- 云端可展示审批状态；策略允许时只读工具可自动放行。
- 超时策略：拒绝或转人工，按任务配置。

## 8. 事件统一

- **seq 由云端分配**：本地只产生"事件提议"，经 `event` 消息到云端，由云端 `append_event` 在事务中分配 `seq` 并落库。
- hzb_qoder 桌面 UI 消费同一套 SSE schema，即可渲染云端驱动执行。
- 本地独立会话（非云端驱动）继续用本地事件存储；一旦被云端执行接管，以云端事件为事实来源。

## 9. 数据边界与隐私

- 原始文件、浏览器登录态、本地工作区**默认不出本地**。
- 云端只接收：工具输出摘要、必要文本片段、artifact 引用。
- 产物默认留本地（已定）；任务需要云端访问时，用户授权后上传对象存储。
- 敏感文件读取在本地拒绝；导出/上传前脱敏。

## 10. 取消与超时

- 云端取消 → `cancel` 消息 → 本地尽力中止（可中断工具）；`terminal-*` 用 `terminal-stop` 收尾。
- 每次调用有 `deadlineMs`；超时按工具风险决定重试或失败。
- 设备离线超过阈值 → 该步骤 `NEEDS_ATTENTION`，由用户决定等待/换设备/终止。

## 11. 安全

- 出站 wss + 设备令牌（已定；mTLS 后置）。
- 按设备工具白名单；指纹变更重确认；禁用即拒。
- 路径沙箱复用 hzb_qoder 的 `resolve + relative_to(root)`，拒绝符号链接逃逸与敏感文件。
- 消息大小/速率限制；审计所有调用（不含正文/凭据）。
- 云端不保存本地凭据；本地不接受云端下发的任意命令。

## 12. 数据模型新增（云端）

| 表 | 关键字段 |
|---|---|
| `devices` | id, tenant_id, principal_id, name, os, status(online/offline/revoked), token_hash, capabilities_json, last_seen_at, created_at |
| `device_tools` | device_id, tool_name(varchar 128), read_only, require_approval, fingerprint(char 64), enabled, last_seen_at；PK(device_id, tool_name) |
| `local_invocations` | id, tenant_id, execution_id, step_id, device_id, tool_name, request_id(unique), status, input_hash, output_summary, artifact_ref, attempt, deadline_at, error_json, created_at |

也可给现有 `tool_invocations` 增加 `device_id` / `request_id` 两列复用。

一次执行默认绑定单设备：`executions.host_device_id` 为单值。

## 13. 端到端时序

```mermaid
sequenceDiagram
  participant U as 用户
  participant API as 云端 API
  participant WF as Root Workflow
  participant DG as Device Gateway
  participant LC as Local Connector
  participant T as 本地工具
  U->>API: POST /executions（或桌面发起）
  API->>WF: Dispatcher 启动
  WF->>DG: local_tool_call(device, tool, args)
  DG->>LC: tool_call(requestId, deadline)
  alt 需要审批
    LC-->>U: 审批卡（预览+指纹）
    U-->>LC: approve
  end
  LC->>T: 执行
  T-->>LC: 结果
  LC-->>DG: tool_result
  DG-->>WF: activity 返回
  WF->>API: append_event(tool_call_start/end)
  API-->>U: SSE 推送
```

## 14. 接入点

- [mcp-tools.md](mcp-tools.md)：Device Gateway 作为工具来源之一。
- [harness.md](harness.md)：`local_tool_call` 作为 activity 纳入 dispatch/恢复。
- [event-protocol.md](event-protocol.md)：本地事件经云端分配 seq。
- [security.md](security.md)：设备令牌、白名单、指纹、审计。
- [data-model.md](data-model.md)：`devices` / `device_tools` / `local_invocations`。
- [roadmap.md](roadmap.md)：P2 交付。
- [cloud-local-runtime.md](cloud-local-runtime.md)：执行归属/交接、上下文与记忆交换。
- [protocol.md](protocol.md)：消息契约与 TaskPackage Schema。

## 15. 已定决策

| # | 决策 | 结论 |
|---|---|---|
| 1 | 审批位置 | **默认本地审批**；只读工具可按云端策略自动放行 |
| 2 | 产物归属 | **默认留本地**；任务需要云端访问时，用户授权后上传对象存储 |
| 3 | 设备身份 | **令牌优先**（OS Keychain 存储）；mTLS 后置 |
| 4 | 执行绑定 | **单设备起步**；多设备后置 |
| 5 | 无桌面 App | **不允许调本地**，Connector 必须在线 |