# 云 + 本地 Agent 平台整体技术方案

> 本文是总纲：把云端 ai_agent、本地 hzb_qoder、契约协议、个人助理整合成一套可实施的技术方案。
> 各模块的细节以对应专项文档为准，本文负责**边界、接口、依赖、数据流、演进**。

## 1. 目标、约束与原则

**目标**：一次 Agent 执行可持续数天、跨进程恢复、可编排、可多 Agent、可对接本地能力、可主动推进（助理）。

**约束**：单区域自托管；数据库 MySQL 8.0；不引入 Agent 框架；MCP-first。

**原则**：

1. 确定性编排与副作用分离（Temporal Workflow / Activity）。
2. 单宿主 + epoch 栅栏：同一执行同一时刻只有一个推进者。
3. 契约优先：双端以 JSON Schema 为唯一事实来源。
4. 事件事实来源在 MySQL，Redis 只做分发。
5. 默认保守：有副作用先审批；助理默认建议级。
6. 能力协商而非版本判断。

## 2. 系统分层与总体架构

```mermaid
flowchart TB
  subgraph Client[接入]
    WEB[Web / GUI]
    EXT[IM / Webhook]
  end
  subgraph Cloud[云端 ai_agent]
    RP[Reverse Proxy]
    API[Control API / SSE]
    AUTH[Auth & Tenant]
    EXEC[Execution Service]
    DISP[Dispatcher]
    TMP[Temporal]
    WRK[Durable Worker]
    RT[AgentRuntime]
    HARN[Harness]
    MCPG[MCP Gateway]
    SKR[Skill Registry]
    DG[Device Gateway]
    ASST[Assistant]
    EVT[Event Outbox / Relay]
    MEM[Context / Memory]
    DB[(MySQL)]
    RDS[(Redis)]
    OSS[(Object Storage)]
  end
  subgraph Local[本地 hzb_qoder]
    CONN[Local Connector]
    SUP[Local Supervisor]
    TOOLS[Local Tools]
    UI[Desktop UI]
  end

  WEB --> RP --> API
  EXT --> API
  API --> AUTH --> EXEC
  EXEC --> DISP --> TMP
  TMP --> WRK
  WRK --> RT
  WRK --> HARN
  WRK --> MCPG
  WRK --> DG
  WRK --> MEM
  WRK --> EVT
  ASST --> EVT
  EVT --> RDS --> API
  API --> DB
  WRK --> DB
  ASST --> DB
  WRK --> OSS
  MCPG --> SKR
  DG <-->|wss| CONN
  CONN <--> SUP --> TOOLS
  CONN <--> UI
```

分层：

| 层 | 云端 | 本地 |
|---|---|---|
| L0 接入 | API / SSE / Webhook / Device Gateway | Connector / Desktop UI |
| L1 应用 | Auth、Execution、Assistant | Supervisor |
| L2 编排 | Temporal Workflow、Dispatcher | — |
| L3 执行 | Worker + Activity、AgentRuntime | Tool Executors |
| L4 能力 | MCP/Skill/Builtin、Memory、Device | 本地工具 |
| L5 数据 | MySQL / Redis / MinIO / Temporal DB | memory.db / 本地文件 |
| L6 运维 | OTel / 备份 / 部署 | 桌面更新 / 日志 |

## 3. 模块清单与职责矩阵

> 每个模块的可执行 RFC（接口签名 + 表 + 状态机 + 测试点）见 [rfc/README.md](rfc/README.md)。

| 模块 | 层 | 职责 | 专项文档 |
|---|---|---|---|
| M1 接入层 | L0 云 | REST/SSE/Webhook、设备网关入口 | [api-contract](api-contract.md)、[event-protocol](event-protocol.md) |
| M2 认证与租户 | L1 云 | OIDC/JWT、租户上下文、API Key | [security](security.md) |
| M3 执行服务 | L1 云 | 创建/查询/控制、Dispatcher 补投 | [harness](harness.md)、[durable-runtime](durable-runtime.md) |
| M4 工作流编排 | L2 云 | Root/Task/Assistant/Schedule Workflow | [durable-runtime](durable-runtime.md)、[multi-agent](multi-agent.md) |
| M5 Activity 执行层 | L3 云 | LLM/MCP/File/Notify/local_tool_call | [durable-runtime](durable-runtime.md) |
| M6 AgentRuntime | L3 云 | Planner/Agent Loop/Context/Memory/Evaluator/Aggregator | [harness](harness.md) |
| M7 Harness 控制面 | L3 云 | Dispatch/Lifecycle/Recovery/Policy/Budget/Scheduler/Event/Audit | [harness](harness.md) |
| M8 工具系统 | L4 云 | MCP Gateway、Skill Registry、Builtin 适配器 | [mcp-tools](mcp-tools.md)、[personal-assistant](personal-assistant.md) |
| M9 设备协同 | L4 云 | Device Gateway、工具桥、审批、交接 | [local-connector](local-connector.md)、[protocol](protocol.md) |
| M10 事件与 SSE | L4 云 | outbox、relay、重放、配额 | [event-protocol](event-protocol.md) |
| M11 上下文与记忆 | L4 云 | token 预算、历史、画像、承诺 | [cloud-local-runtime](cloud-local-runtime.md) |
| M12 个人助理 | L4 云 | Event Inbox、Router、目标、提醒、草稿 | [personal-assistant](personal-assistant.md) |
| M13 数据与存储 | L5 云 | MySQL、Redis、对象存储、Temporal 库 | [data-model](data-model.md) |
| M14 运维与可观测 | L6 云 | 部署、备份、OTel、告警 | [deployment](deployment.md)、[observability](observability.md) |
| L1 Local Connector | 本地 | 出站连接、注册、工具桥、outbox、审批 | [local-connector](local-connector.md) |
| L2 Local Tools | 本地 | workspace/browser/coding/terminal/artifact/skill | [local-connector](local-connector.md) |
| L3 Local UI | 本地 | 事件渲染、审批卡、通知 | [joint-development](joint-development.md) |
| C1 契约 | 共享 | schema、codegen、fixtures、conformance | [protocol](protocol.md)、[joint-development](joint-development.md) |

## 4. 关键数据流

### 4.1 交互式执行

```text
Client → API → execution+dispatch(事务) → Dispatcher → Temporal start
  → Worker → Root Workflow → Planner Activity → Agent Loop(LLM/MCP)
  → append_event(outbox) → Relay → Redis → SSE → Client
```

### 4.2 本地工具桥

```text
Root Workflow → local_tool_call Activity → Device Gateway → wss → Connector
  → 本地审批/执行 → tool_result → Activity → 落账 → 事件
```

### 4.3 执行交接

```text
源宿主到安全边界 → TaskPackage + sha256 → handoff_request
  → 目标校验 → epoch++ → 目标接管 → 源侧 SUSPENDED/DELEGATED
```

### 4.4 定时执行

```text
Temporal Schedule → occurrence(唯一键) → execution_start dispatch → Root Workflow
```

### 4.5 助理事件

```text
事件源 → Event Inbox(去重) → Router → Assistant Workflow
  → 抽取承诺/决策 → 动作(MCP/插件/本地) → 通知 → 更新承诺/偏好
```

## 5. 分模块技术方案

### M1 接入层
- 职责：REST、SSE、Webhook 验签、Device Gateway 入口。
- 接口：`/v1/executions`、`/v1/executions/{id}/events`、`/v1/webhooks/*`、`/v1/devices/connect`。
- 失败模式：慢客户端断开（不影响 Worker）、Webhook 重放（签名+去重）。
- 关键点：API 不承载长循环；SSE 先重放后实时。

### M2 认证与租户
- 职责：OIDC/JWT、API Key、租户注入、设备令牌。
- 接口：中间件注入 `tenant_id/principal_id`；设备握手校验。
- 失败模式：跨租户 IDOR（应用层强制 tenant 谓词 + 复合键 + 测试）。
- 关键点：MySQL 无 RLS，靠 repository 强制。

### M3 执行服务
- 职责：创建/查询/控制执行；Dispatcher 补投。
- 接口：`POST/GET /v1/executions`、pause/resume/cancel/input。
- 数据：`executions`、`workflow_dispatches`、`idempotency_records`。
- 失败模式：创建与提交之间崩溃（dispatch 补投 + 稳定 workflow ID）。
- 关键点：API 不直接启动工作流。

### M4 工作流编排
- 职责：Root/Task/Assistant/Schedule Workflow，只做确定性编排。
- 接口：调用 Activity；signal/query；child workflow。
- 失败模式：非确定性回放、长历史。
- 关键点：`workflow.now/random`、`continue_as_new`、Build ID 版本化。

### M5 Activity 执行层
- 职责：LLM、MCP、文件、通知、本地工具调用。
- 接口：每个 Activity 有超时、重试策略、幂等键。
- 失败模式：外部结果未知（`RESULT_UNKNOWN`）、重复计费。
- 关键点：所有网络/磁盘/第三方在 Activity。

### M6 AgentRuntime
- 职责：Planner、Agent Loop、Context、Memory、Evaluator、Aggregator、多 Agent。
- 接口：纯计算 + 调用 Activity；不直接访问网络。
- 失败模式：上下文爆窗、循环不收敛、验收误判。
- 关键点：token 预算、停止条件（no_progress/step_guard）、叶子证据验收。

### M7 Harness 控制面
- 职责：Dispatch、Lifecycle、Recovery、Policy、Budget、Scheduler、Event、Audit、Observability。
- 接口：`start/signal/cancel/query`、`append_event`、`update_projection`。
- 失败模式：投影与运行时不一致、预算失控。
- 关键点：Reconciler 以 Temporal 为准修复投影；预算硬上限。

### M8 工具系统
- 职责：MCP Gateway（连接池/策略/审计）、Skill Registry（解析/注入/脚本）、Builtin 适配器。
- 接口：`mcp:{server}:{tool}`、`skill:{id}`、`builtin:*`。
- 失败模式：工具投毒、schema 漂移、超时。
- 关键点：描述不可信包装、指纹复审、schema 计费。

### M9 设备协同
- 职责：Device Gateway、工具桥、审批桥、交接。
- 接口：`protocol.md` 消息；`local:{device}:{tool}`。
- 失败模式：离线、重复投递、脑裂、交接崩溃。
- 关键点：单宿主 + epoch、outbox 补传、审批本地默认。

### M10 事件与 SSE
- 职责：outbox、relay、SSE 重放、限流。
- 接口：`GET /v1/executions/{id}/events`；事件信封。
- 失败模式：Redis 清空、乱序、慢客户端。
- 关键点：MySQL 事实来源；seq 云端分配；Redis 可降级轮询。

### M11 上下文与记忆
- 职责：token 预算、历史裁剪/压缩、画像、承诺、语义（可选）。
- 接口：`context.build`、`memory.get/put`（写权归人）。
- 失败模式：爆窗、记忆污染、跨租户泄露。
- 关键点：引用而非原文；删除 tombstone；模型不自写长期记忆。

### M12 个人助理
- 职责：Event Inbox、Router、目标/承诺、提醒、草稿、通知。
- 接口：事件源接入、`assistant_*` 事件、审批。
- 失败模式：打扰过度、误抽取、注入。
- 关键点：默认 L1；对外发送只起草；防打扰策略。

### M13 数据与存储
- 职责：MySQL（业务 + Temporal 持久化）、Redis、MinIO。
- 接口：repository、Alembic（仅业务库）。
- 失败模式：备份不一致、TEXT 唯一索引。
- 关键点：类型映射、复合键、同时间点恢复。

### M14 运维与可观测
- 职责：Compose 部署、备份、OTel、告警、运行手册。
- 接口：指标/日志/trace 字段。
- 失败模式：Worker 全挂、outbox 积压、Temporal 故障。
- 关键点：启动顺序、健康检查、灾难恢复演练。

### L1 Local Connector
- 职责：出站 wss、注册、心跳、工具桥、outbox、审批。
- 接口：`protocol.md`；复用本地工具 spec。
- 失败模式：断线、版本不兼容、指纹漂移。
- 关键点：令牌、白名单、本地审批、请求去重。

### L2 Local Tools
- 职责：workspace/browser/coding/terminal/artifact/skill。
- 接口：`readOnly`/`requireApproval` + 预览/指纹。
- 失败模式：路径逃逸、越权、无沙箱脚本。
- 关键点：复用现有实现；Skill 默认不开放。

### L3 Local UI
- 职责：事件渲染、审批卡、通知、设备管理。
- 接口：消费云端 SSE；本地事件镜像。
- 失败模式：事件不一致。
- 关键点：以云端 seq 为准。

### C1 契约与联合开发
- 职责：schema、codegen(ts/py)、fixtures、conformance。
- 接口：`protocol.md` 为人类可读源。
- 失败模式：两端漂移。
- 关键点：CI 生成检查 + 兼容矩阵 + 能力协商。

## 6. 模块间接口

| 调用方 | 被调方 | 方式 |
|---|---|---|
| API | Execution Service | 进程内 |
| Execution Service | Dispatcher/Temporal | 事务 + Client |
| Workflow | Activity | Temporal |
| Activity | MCP Gateway | 内部 RPC |
| Activity | Device Gateway | 内部 RPC → wss |
| Workflow | 事件 | append_event Activity |
| Relay | Redis | Stream |
| Assistant | Event Inbox/Router | 内部 RPC |
| 本地 Connector | 本地工具 | 进程内 |
| 双端 | 契约 | JSON Schema |

## 7. 横切关注点

| 关注点 | 方案 |
|---|---|
| 租户隔离 | 应用层强制 tenant + 复合键 + 静态检查 + IDOR 测试 |
| 幂等 | 请求键 / workflow ID / activity 账本 / event seq / requestId |
| 版本 | protocol / workflow / application / schema / tool fingerprint |
| 安全 | 认证、沙箱、SSRF、注入防御、审批、密钥引用 |
| 可观测 | 统一 trace 字段（tenant/execution/workflow/activity/tool） |
| 预算 | token / 工具 / 存储 / 并发，硬上限 |
| 恢复 | Activity 边界、outbox、epoch 栅栏、交接回滚 |

## 8. 部署拓扑

```text
reverse-proxy
agent-api
agent-dispatcher
agent-worker
agent-scheduler
agent-mcp-gateway
agent-device-gateway
agent-event-relay
agent-assistant        # 可为 worker 角色，先独立容器便于扩缩
agent-assistant-scanner  # 定时巡检：到期提醒、静默时段、日上限
temporal / temporal-ui
mysql
redis
minio
otel-collector
```

启动顺序：MySQL → Alembic → Temporal → Redis/MinIO/OTel → Dispatcher → Worker → MCP/Device Gateway → Relay → Assistant → API。

## 9. 数据模型总览

- 平台：`tenants/principals/workspaces/executions/execution_steps/events/outbox/workflow_dispatches/idempotency_records/approvals/artifacts`。
- 工具：`mcp_servers/mcp_tools/tool_invocations`。
- 协同：`devices/device_tools/local_invocations/handoffs/context_snapshots/memory_shares`。
- 助理：`event_inbox/assistant_goals/assistant_commitments/assistant_reminders/assistant_actions/assistant_preferences`。

详见 [data-model](data-model.md) 与各专项。

## 10. 演进路线

| 阶段 | 交付 |
|---|---|
| P1 MVP | 云端 durable 内核 + 远程 MCP + SSE + HITL |
| P2 | Local Connector + DAG 多 Agent + 交接 |
| P3 | Skill + 上下文/记忆 + 调度 + 预算 |
| P4 | 评估 + 加固 + 发布 |
| A0–A4 | 个人助理（横切 P1–P4；A0/A1 已落地） |

详见 [roadmap](roadmap.md)、[mvp](mvp.md)。

## 11. 质量属性与风险

| 属性 | 目标 |
|---|---|
| 恢复 | 已完成 Activity 不重跑；RPO ≤ 15m，RTO ≤ 60m |
| 实时 | SSE P95 < 2s；API P95 < 300ms |
| 并发 | 每租户 20 执行、每执行 8 子 Agent |
| 安全 | 全链路 TLS、租户隔离、审批、沙箱 |
| 成本 | 预算硬上限 + 用量记账 |

| 风险 | 对策 |
|---|---|
| Temporal 运维复杂 | Compose 起步、托管可选、手册先行 |
| MySQL 无 RLS | 应用层强制 + 测试 |
| 本地不可信 | 白名单 + 本地审批 + 指纹 + 审计 |
| 上下文爆窗 | 预算 + 裁剪 + 压缩 |
| 助理打扰 | 频率上限 + 静默 + 置信度 |

## 12. 文档索引

需求 [requirements](requirements.md)｜架构 [architecture-overview](architecture-overview.md)｜内核 [durable-runtime](durable-runtime.md)｜Harness [harness](harness.md)｜状态机 [state-machine](state-machine.md)｜数据 [data-model](data-model.md)｜API [api-contract](api-contract.md)｜事件 [event-protocol](event-protocol.md)｜MCP [mcp-tools](mcp-tools.md)｜多 Agent [multi-agent](multi-agent.md)｜安全 [security](security.md)｜可观测 [observability](observability.md)｜部署 [deployment](deployment.md)｜测试 [testing](testing.md)｜MVP [mvp](mvp.md)｜路线 [roadmap](roadmap.md)｜云本地 [local-connector](local-connector.md) [cloud-local-runtime](cloud-local-runtime.md)｜契约 [protocol](protocol.md)｜联合开发 [joint-development](joint-development.md)｜助理 [personal-assistant](personal-assistant.md)｜ADR [index](adr/README.md)。