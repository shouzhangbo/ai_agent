# RFC-19 Agent SDK 技术选型与协议设计

> 状态：Draft v1.0（方案，未进入开发）
> 目标：建设对外可用的 Agent SDK，支撑两类场景：**S1 全栈简单 AI 对话**、**S2 内嵌宿主项目做业务 AI 增强**。

## 1. 范围与职责

- 提供可嵌入的 Agent 能力：Agent 循环、工具调用、MCP、权限审批、Hooks、会话管理、流式事件。
- 不负责：云端多租户调度、计费、Temporal 工作流（由平台侧或宿主负责）。
- 与平台关系：SDK 协议与 [event-protocol.md](../event-protocol.md) 保持同一套信封语义（`schemaVersion/eventId/seq/ts/traceId/payload`），可被平台 Runtime 复用或桥接；不复制平台的 execution/task/approval 业务表。

## 2. 语言选型

### 2.1 行业参考

| 产品 | 语言 | 架构要点 |
|---|---|---|
| opencode | TypeScript（Bun + Effect，29 packages） | 核心是 HTTP Server（REST + SSE），`@opencode-ai/sdk` 由 OpenAPI 自动生成的类型安全客户端 |
| Qoder Agent SDK | TypeScript / Python / Java | 三语言共用 `qodercli` 运行时协议（本地 stdin/stdout JSONL）；能力面 TS 最全，Java 较窄 |
| Claude Agent SDK | TypeScript / Python | 底层为 Claude Code CLI；TS 版本领先，部分 hook 仅 TS |
| OpenAI Agents SDK | Python / TypeScript | 原语：Agent / Handoff / Guardrail / Session / Tracing |
| Google ADK | Python / TypeScript / Go / Java / Kotlin | 多语言 SDK，绑定 A2A 与 Google Cloud 部署 |
| LangGraph | Python / JS | 图状态编排 + checkpointer |
| Mastra / Vercel AI SDK | 仅 TypeScript | JS/TS 全栈框架与流式 UI 生态 |
| Microsoft Agent Framework | .NET / Python | 企业栈 |

结论：**TS + Python 是主流 Agent SDK 的必备双线**；Java/Go 等通过"同一运行时 + 薄封装"延伸，没有谁在非主语言里重写 Agent 循环。

### 2.2 决策

1. **首版 SDK 语言：TypeScript**（Node.js 18+）。
2. **第二官方语言：Python 3.10+**（P2 阶段，薄封装）。
3. **核心形态：单一运行时 + 语言无关协议**
   - TS 核心库既可进程内 `import` 使用，也可作为独立 `runtime` 进程运行（`agent-runtime --stdio` JSONL / `agent-runtime serve` HTTP+SSE）。
   - 协议 schema（JSON Schema）是唯一事实源，各语言类型由 schema 生成；本地走 JSONL over stdio，远程走 HTTP + SSE，共用同一 Message 模型。
4. **宿主语言不限**：宿主自定义工具由 SDK 侧注册，通过 `tool_call_request → tool_result` 跨进程回调，无需在每种语言重写内核。

### 2.3 选型理由与被否决方案

| 方案 | 结论 | 原因 |
|---|---|---|
| TypeScript 主 + Python 次 + 协议中立 | ✅ 采纳 | S1 全栈对话：前端/SSE/类型共享端到端；生态（Next.js、Vercel AI SDK、React）在 TS 侧；与 opencode 同路线 |
| Python 主 | ❌ | AI 生态强，但全栈对话、流式类型共享、前端集成弱于 TS，需额外网关/生成链路 |
| TS only（无协议层） | ❌ | S2 宿主可能是 Python/Java/Go/.NET，无法内嵌 |
| 每种语言各写一套 Agent 循环 | ❌ | 维护成本指数级，行为漂移不可避免；对齐 Qoder/Claude 做法 |
| Go / Java 主 | ❌ | 并发与分发好，但模型/工具/MCP 生态与开发者基数不如 TS/Python |

## 3. 架构与包结构

```text
宿主应用（TS / Python / ...）
  └─ SDK 薄封装（类型生成 + 事件流解码 + 会话控制）
       ├─ 进程内：调用 @agent-sdk/core
       └─ 跨进程：JSONL over stdio 或 HTTP + SSE  ⇄  agent-runtime
                                                    ├─ Agent 循环
                                                    ├─ Session 持久化 / 重放
                                                    ├─ 工具执行（内置 + 宿主回调 + MCP）
                                                    ├─ 权限 / Hooks
                                                    └─ 模型请求（多 Provider）
```

| 包 | 职责 |
|---|---|
| `@agent-sdk/schema` | JSON Schema、生成类型（TS/Py 等）、fixtures、协议版本常量 |
| `@agent-sdk/core` | Agent 循环、会话、工具注册表、权限策略、Hooks、MCP Client、模型适配 |
| `@agent-sdk/runtime` | 可执行运行时：`--stdio`（JSONL）与 `serve`（HTTP + SSE）两种传输入口 |
| `@agent-sdk/sdk` | 对外入口：`query()`、`createClient()`、`openSession()`、`transport`/进程控制 |
| `@agent-sdk/plugin` | 插件扩展点（工具、Hook、中间件） |
| `@agent-sdk/react` | 可选：`useChat` 风格流式 Hook |
| `agent-sdk`（Python，P2） | 薄封装：类型生成 + stdio/HTTP 传输 + `query()` / `SDKSession` |
| `agent-sdk`（Java/Go，按需） | 仅协议客户端生成，不承诺内置工具 |

## 4. 协议设计

### 4.1 设计原则

- **协议版本协商**：首帧 `system_init` 声明 `protocolVersion`；不支持则返回 `PROTOCOL_VERSION_UNSUPPORTED`。
- **双传输同模型**：stdio JSONL 每行一个 Message；HTTP 用 `POST /v1/sessions/{id}/messages` 发送、`GET /v1/sessions/{id}/events`（SSE）接收。
- **可重放**：单个 session 内事件 `seq` 从 1 严格递增；客户端断线后带 `afterSeq`/`Last-Event-ID` 续传。
- **幂等**：客户端消息带 `requestId`，运行时按 `requestId` 去重（TTL 至少覆盖重试窗口）。
- **信封对齐**：[event-protocol.md](../event-protocol.md) 的 `schemaVersion/eventId/seq/ts/traceId/payload`，`type` 统一 snake_case。
- **payload 可 JSON 序列化，不含明文密钥**；大内容用附件/引用 ID。
- **终态事件后关闭流**；心跳用 SSE 注释帧 `: keepalive` 或 runtime 的 `heartbeat` 消息（不占 seq）。

### 4.2 消息信封

```json
{
  "schemaVersion": 1,
  "eventId": "evt_01J...",
  "sessionId": "ses_...",
  "turnId": "turn_...",
  "seq": 42,
  "type": "tool_call_start",
  "ts": "2026-12-16T10:00:00.123Z",
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "requestId": "req_...",
  "payload": {}
}
```

- `requestId` 仅客户端发起的消息必填；运行时回包在 payload 中回显 `inReplyTo`。
- `turnId` 标识一轮用户输入（一条 `user_message` 触发的完整执行）。

### 4.3 消息类型

**客户端 → 运行时**

| 类型 | 关键 payload | 说明 |
|---|---|---|
| `user_message` | `content`（文本/多段）、`attachments` | 发起或追问一轮 |
| `interrupt` | `reason` | 中断当前 turn |
| `permission_response` | `permissionId`、`decision`（allow_once / allow_always / deny）、`updatedInput?` | 响应权限审批 |
| `tool_result` | `toolCallId`、`ok`、`output` / `error` | 宿主侧工具回传结果 |
| `session_control` | `action`（pause / resume / cancel）、`afterSeq?` | 会话控制与重放游标 |
| `config_update` | `model?`、`permissionMode?`、`mcpServers?` | 运行时配置热更新 |

**运行时 → 客户端**

| 类型 | 关键 payload | 说明 |
|---|---|---|
| `system_init` | `protocolVersion`、`runtimeVersion`、`sessionId`、`tools`、`model`、`capabilities` | 握手首帧 |
| `session_state` | `state`、`turnId` | 状态迁移通知 |
| `assistant_delta` | `text` | 流式文本增量 |
| `assistant_message` | `content` | 完整助手消息 |
| `thinking` | `text`/`summary` | 推理摘要（可配置关闭） |
| `plan_update` | `items[{id,title,status}]` | 计划进展 |
| `tool_call_request` | `toolCallId`、`name`、`input`、`origin`（builtin / host / mcp） | 请求执行工具；`origin=host` 时等待客户端 `tool_result` |
| `tool_call_start` / `tool_call_result` | `toolCallId`、`name`、`input`/`ok`、`output`/`error`、`durationMs` | 工具执行生命周期 |
| `permission_request` | `permissionId`、`toolName`、`input`、`riskLevel`、`options` | 需要人工审批 |
| `subagent_event` | `parentToolCallId`、`agentName`、嵌套事件 | 子 Agent 事件（P1） |
| `result` | `subtype`（success / error / max_turns / cancelled）、`result`、`usage`、`cost?` | turn 终态 |
| `error` | `code`、`message`、`retryable` | 错误 |
| `heartbeat` | `ts` | 保活 |

### 4.4 会话与多轮

- **一次性**：`query({ prompt, options })` → 异步可迭代事件流，结束于 `result`。
- **多轮**：`client.openSession(options)` 返回会话句柄；`session.send(message)` / 传入异步消息流；`session.events()` 订阅事件；会话内 `sessionId` 不变、`turnId` 每轮新生成。
- **恢复**：持久化 `sessionId + seq`，新连接携带 `afterSeq` 重放未消费事件，再继续实时流。
- **会话持久化**：运行时本地存储（SQLite/JSONL，按配置），保留消息、事件、游标；`persistSession`/`resumeSessionAt` 可配。

### 4.5 工具与 MCP

- **内置工具**：运行时实现（读文件、写/编辑、搜索、Shell、Web 等），受权限策略约束。
- **宿主工具**：SDK 注册 `{ name, description, inputSchema(JSON Schema), handler }`；运行时发 `tool_call_request(origin=host)`，SDK 执行后回 `tool_result`；超时/断线错误回传。
- **MCP**：运行时作为 MCP Client 连接 stdio / HTTP MCP Server（配置同 `mcpServers`）；工具自动并入工具列表并在 `system_init.tools` 暴露。
- **工具输入校验**：统一按 `inputSchema` 校验，非法输入返回 `INVALID_TOOL_INPUT` 不执行。

### 4.6 权限与 Hooks

- **权限模式**：`default`（危险操作询问）/ `acceptEdits` / `plan`（只读规划）/ `bypassPermissions`（显式开启，仅受信环境）。
- **审批流**：运行时发 `permission_request` → 客户端展示并回 `permission_response`；超时按 `deny` 处理；`allow_always` 仅对同一工具+会话生效。
- **Hooks**：`pre_tool_use`、`post_tool_use`、`user_prompt_submit`、`session_start`、`session_end`、`pre_compact`（P1）；返回可拦截/改写入参与结果。

### 4.7 流式与断线恢复

- **本地 stdio**：行分隔 JSON，一行一 Message；stdout 仅协议数据，日志走 stderr。
- **远程 SSE**：`event: <type>`、`id: <seq>`、`data: <信封 JSON>`；支持 `Last-Event-ID` 续传；心跳不占 seq；终态关闭连接。
- **取消传播**：`interrupt`/`cancel` 中断进行中的模型请求与工具调用，运行中 turn 以 `result.cancelled` 收尾。
- **背压**：stdout 写满时运行时暂停生产事件；客户端慢消费不丢事件（有持久化时按 seq 重放）。

### 4.8 认证

- 远程：`Authorization: Bearer <token>`；SDK 提供 `accessTokenFromEnv()`（读取约定环境变量）。
- 本地：复用本机登录态或显式 PAT；凭证不写入事件与日志。

### 4.9 错误码

| code | 含义 |
|---|---|
| `PROTOCOL_VERSION_UNSUPPORTED` | 协议版本不兼容 |
| `AUTH_FAILED` | 认证失败 |
| `INVALID_REQUEST` / `INVALID_TOOL_INPUT` | 请求或工具入参不合法 |
| `SESSION_NOT_FOUND` | 会话不存在或已过期 |
| `TOOL_DENIED` | 权限拒绝 |
| `TOOL_EXECUTION_FAILED` / `TOOL_TIMEOUT` | 工具失败/超时 |
| `MODEL_ERROR` | 模型调用失败（`retryable` 标记可重试） |
| `RATE_LIMITED` | 限流 |
| `CANCELLED` | 用户中断 |
| `TIMEOUT` | 总体超时 |

## 5. 状态机

**Session**：`idle → running → (waiting_permission | waiting_tool | waiting_input) → running → completed | failed | cancelled`；断线重连进入 `running` 并重放。

**Turn**：`pending → streaming → tool_executing? → completed | failed | cancelled`。

**Permission**：`pending → allowed | denied | expired`。

本地持久化（运行时可配）：`sessions(session_id, created_at, ...)`、`messages(session_id, seq, turn_id, type, payload)`、`cursors(session_id, acked_seq)`。

## 6. 失败模式与对策

| 失败 | 对策 |
|---|---|
| 协议版本不兼容 | 握手校验，返回 `PROTOCOL_VERSION_UNSUPPORTED`，不进入执行 |
| 运行时进程崩溃 | 宿主检测退出，按 `sessionId + afterSeq` 重建并重放；未完成 turn 标 `failed` |
| 客户端断线 | 事件按 seq 持久化，重连带 `afterSeq` 续传；幂等 `requestId` 去重 |
| 重复发送消息 | `requestId` 去重，不重复触发 turn |
| 宿主工具无响应 | `tool_result` 超时 → `TOOL_TIMEOUT` 回传模型，不阻塞会话 |
| 权限审批超时 | 按 `deny` 收尾并记录审计事件 |
| MCP Server 不可用 | 启动时降级剔除其工具并告警；调用时返回工具级错误 |
| 慢消费者 | 重启从游标重放，不丢事件 |
| 密钥泄露 | 凭证只走环境变量/请求头，事件与日志脱敏 |

## 7. 实施分期

| 期 | 交付 | 验收 |
|---|---|---|
| P0 内核 | `schema` + `core` + `runtime --stdio` + `sdk`（`query()`/`openSession()`）+ 内置工具 + 权限回调 + MCP Client + 最小全栈对话 demo（HTTP + SSE） | TS SDK 在 demo 中完成多轮对话、工具调用、审批、中断 |
| P1 生产化 | Hooks、子 Agent 事件、会话持久化与断线重放、`serve` HTTP+SSE 传输、宿主自定义工具跨进程回调、`react` hooks | 断线重连不丢不重；宿主工具往返通过；npm 包发布 |
| P2 多语言与扩展 | Python 薄 SDK（生成类型 + stdio/HTTP）、插件系统、追踪/评估、Java/Go 按需生成 | Python 跑通与 TS 相同样例，协议一致性 fixtures 全绿 |

## 8. 测试点

- T-19-01 协议信封字段完整，`seq` 单会话严格递增，终态后关流。
- T-19-02 stdio JSONL 与 HTTP SSE 两种传输产生等价事件序列（同 fixtures）。
- T-19-03 多轮会话 `sessionId` 稳定、`turnId` 每轮递增。
- T-19-04 断线后 `afterSeq`/`Last-Event-ID` 重放不丢不重。
- T-19-05 重复 `requestId` 不重复执行 turn。
- T-19-06 `interrupt` 中断流式输出与工具执行，收尾为 `result.cancelled`。
- T-19-07 权限 `allow_once/allow_always/deny/超时` 四分支正确。
- T-19-08 宿主工具跨进程回调成功、超时、非法入参三类结果正确。
- T-19-09 MCP 工具自动发现并可在会话内调用；Server 不可用时降级。
- T-19-10 `protocolVersion` 不兼容返回 `PROTOCOL_VERSION_UNSUPPORTED`。
- T-19-11 运行时崩溃重建后从游标恢复，未完成 turn 标 `failed`。
- T-19-12 Python P2 SDK 通过相同协议 fixtures（跨语言一致性）。

## 9. 风险与取舍

- **TS/Python 双栈维护**：靠 schema 单一事实源 + 跨语言 fixtures 约束，不手写两套类型。
- **子进程跨平台**：Windows 信号/路径差异需专门用例；优先提供进程内模式规避。
- **stdio 背压与缓冲**：控制单行大小上限，超大内容走引用/附件。
- **安全边界**：`bypassPermissions` 默认关闭；宿主工具与内置工具统一过权限与 schema 校验。
- **能力面差异**：参考 Qoder 经验，TS 作为能力最全版本，Python 保持公共面一致；差异在文档明示。

## 10. 依赖

- [event-protocol.md](../event-protocol.md)（信封与 SSE 约定）
- [protocol.md](../protocol.md)（契约版本与兼容）
- [18-contracts.md](18-contracts.md)（schema/生成/漂移校验）
- [07-harness.md](07-harness.md)（Harness 控制面）
- [08-tools.md](08-tools.md)（工具系统 MCP/Skill/Builtin）
- [capability-alignment.md](../capability-alignment.md)（能力模型跨端对齐）
- 调研来源：opencode SDK 文档、Qoder Agent SDK 文档、Claude Agent SDK、OpenAI Agents SDK、Google ADK、LangGraph、Mastra、Vercel AI SDK。
