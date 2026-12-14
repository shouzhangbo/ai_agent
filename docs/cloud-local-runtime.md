# 云 + 本地 Agent 运行与数据交换规范（执行 / 上下文 / 记忆）

> 配套 [Local Connector 对接规范](local-connector.md)。本文回答：云端 ai_agent 与本地 hzb_qoder 如何分工、如何交接任务、上下文与记忆如何交换。

## 1. 核心模型：单逻辑执行 + 明确宿主 + epoch 栅栏

一次执行始终只有一个**逻辑身份**（`execution_id`），但同一时刻只有一个**宿主（host）**在推进它：

- `host_type`：`cloud` | `local`
- `host_device_id`：本地宿主时的设备
- `host_epoch`：每次交接 +1，作为栅栏令牌（fencing token）

规则：

1. 只有当前 host 能推进状态、发工具调用、写事件。
2. 非 host 发来的事件/结果按 `epoch` 拒绝（防双写/脑裂）。
3. 交接是一次显式的、可审计的状态迁移，不是两边并行执行。
4. 一次执行默认绑定单设备（`host_device_id` 单值）；多设备后置。

## 2. 三种运行模式

| 模式 | 宿主 | 适用 | 本地角色 |
|---|---|---|---|
| **C 云端托管** | 云端 Temporal | 长时、无人值守、多 Agent、定时、多租户 | 工具提供方（经 Connector） |
| **L 本地托管** | 本地 hzb_qoder | 隐私敏感、桌面交互、短任务、本地工作区 | 主执行体 |
| **H 交接中** | 迁移窗口 | 用户手动托管 / 策略触发 | 冻结当前侧，传给目标侧 |

默认：需要定时/长时/多 Agent → C；需要本机隐私数据/桌面操作 → L；中途可显式交接。

## 3. 任务执行分工

| 职责 | 云端托管（C） | 本地托管（L） |
|---|---|---|
| 规划 | 云端 Planner | 本地 task-planner |
| 工具调用 | 云端调远程 MCP + 经 Connector 调本地工具 | 本地直接调；远程能力经云端 |
| 审批 | 有副作用工具转本地确认 | 本地确认 |
| 上下文 | 云端会话/预算 | 本地 memory.db + 预算 |
| 汇总 | 云端 aggregate | 本地 delivery |
| 定时/无人值守 | ✅ | ❌（需交接给云端） |
| 长任务 | ✅ | 超过阈值建议交接 |

**跨宿主工具调用**是允许的：宿主不是工具边界的限制，唯一限制是 `epoch`。

## 4. 执行交接（handoff）

触发：用户点"在云端继续/在本地继续"、任务超过时长阈值、需要定时、设备即将离线。

流程：

1. 源宿主到达**安全边界**（无不可中断 activity/工具在途）。
2. 生成 **TaskPackage**（可移植状态）。
3. 写对象存储，发 `handoff_request(packageRef, epoch)`。
4. 目标侧校验 schema、`epoch++`、成为新宿主、恢复执行。
5. 源侧进入 `SUSPENDED`（云端）或 `DELEGATED`（本地），仅保留审计，拒绝旧 `epoch` 事件。

### TaskPackage

```json
{
  "schemaVersion": 1,
  "executionId": "exec_...",
  "traceId": "...",
  "goal": "生成季度报告",
  "constraints": ["只读外部数据"],
  "acceptance": ["覆盖 3 个维度", "附来源"],
  "plan": { "version": 2, "tasks": [ ... ] },
  "progress": {
    "completed": ["collect", "analyze"],
    "current": "write",
    "evidence": [ { "step": "collect", "ref": "art_..." } ]
  },
  "context": {
    "systemPromptRef": "profile:writer:v3",
    "taskStateRef": "snap:...",
    "historySummaryRef": "sum:...",
    "tokenUsage": { "used": 42000, "left": 58000 }
  },
  "memoryRefs": ["mem:project:q4", "mem:pref:format"],
  "artifactRefs": ["art_..."],
  "approvals": [ { "id": "apr_...", "status": "approved" } ],
  "epoch": 3
}
```

原则：**传状态与引用，不传原始历史和原始文件**。目标侧需要细节时按引用回源拉取（受权限约束）。完整字段与校验规则见 [protocol.md §9](protocol.md#9-taskpackage-schema)。

## 5. 上下文交换

上下文分四类，跨边界规则不同：

| 上下文 | 归属 | 跨界规则 |
|---|---|---|
| 系统提示词 / Agent profile | 各宿主自有 | **不互相注入**；只传 `systemPromptRef`（版本引用） |
| 任务状态（目标/验收/计划/证据） | 随 TaskPackage | **完整传递**（结构化，可审） |
| 对话历史 | 宿主本地 | 只传**摘要 + 引用**；目标可按 slice 回源请求 |
| 工具结果 | 宿主本地 | 只传**有界摘要 + artifact 引用**；原始输出留本地 |
| 附件/文件 | 本地为主 | 传引用；blob 仅在用户授权后传输 |
| token 预算 | 随执行 | 传已用量与剩余量，目标续算 |

关键红线：

- **不把对方的系统提示词拼进自己的系统提示**（跨系统提示注入风险）。
- 目标侧看到的是 `<task_state>` 结构化块，不是另一侧的整段 prompt。
- 历史回源需显式能力（`context.fetch(executionId, range)`），且受权限与租户约束。

## 6. 记忆交换

### 6.1 分层归属

| 记忆 | 权威位置 | 说明 |
|---|---|---|
| 会话历史 | 当前宿主 | 本地 memory.db 或云端会话；另一侧只拿摘要 |
| 用户画像 | **默认本地** | hzb_qoder profile 只读画像；云端仅在显式授权下拿只读镜像 |
| 项目记忆 | 本地 project-memory | 任务相关条目以**引用**进入 TaskPackage |
| 观测/语义记忆 | 各自（业界仍未普遍启用） | 默认不跨边界 |
| 任务级工作记忆 | 随执行 | 由 TaskPackage 的 progress/evidence 承载 |

### 6.2 写权与防污染

- **只有宿主能写自己的记忆**；另一侧永不直写。
- 长期记忆（画像/项目记忆）**写权归人**，模型只读——与 hzb_qoder `agentManaged:false` 一致；云端必须遵守同一规则，不提供模型自写长期记忆的通道。
- 任务级记忆随执行走；会话级记忆留宿主。

### 6.3 同步与删除

- **默认不同步**：记忆是隐私资产，跨界需按任务显式授权。
- 若用户开启镜像：以条目 `id + updated_at + provenance` 同步，逐条 last-writer-wins；删除用 tombstone。
- **删除必须传播**：任一处的删除 tombstone 必须同步到镜像方，且“删除后不得声称能回忆”。

## 7. 数据通道

| 通道 | 用途 |
|---|---|
| `wss` 控制通道 | tool_call / tool_result / approval / event / handoff / cancel |
| 对象存储 | TaskPackage、artifact、大上下文快照（签名 URL） |
| 本地文件引用 | 原始文件、登录态；不默认上传 |
| MySQL / memory.db | 各自元数据；**不跨库直连** |

## 8. 一致性与恢复

- **单宿主 + epoch 栅栏**：杜绝双写；旧 epoch 事件一律拒绝。
- **幂等导入**：TaskPackage 带 `executionId + epoch`，目标重复导入只生效一次。
- **交接失败**：目标未确认前源侧保持 `SUSPENDED`，超时回滚为源宿主。
- **工具桥断线**：见 [Local Connector §6](local-connector.md#6-持久化与恢复关键)（本地 outbox + `request_id` 去重）。
- **取消**：由当前宿主发起，传播到在途桥接调用。

## 9. 数据模型新增（云端）

| 表 | 关键字段 |
|---|---|
| `executions` 增列 | `host_type`, `host_device_id`, `host_epoch`, `suspended_at` |
| `handoffs` | id, execution_id, from_host, to_host, from_epoch, to_epoch, package_ref, status, error_json, created_at |
| `context_snapshots` | id, execution_id, scope(system/task/history), ref, summary, token_estimate, created_at |
| `memory_shares` | id, tenant_id, execution_id, item_ref, direction, consent_at, expires_at |

本地侧：`memory.db` 增 `handoff_state`（execution_id, epoch, role）与本地 outbox。

## 10. 时序

### 10.1 云端托管 + 本地工具

见 [Local Connector §13](local-connector.md#13-端到端时序)。

### 10.2 本地 → 云端交接

```mermaid
sequenceDiagram
  participant L as 本地 hzb_qoder
  participant C as 云端 ai_agent
  participant S as 对象存储
  L->>L: 到达安全边界
  L->>S: 写 TaskPackage
  L->>C: handoff_request(packageRef, epoch)
  C->>C: 校验 schema，epoch++，成为宿主
  C->>S: 读取 TaskPackage
  C->>C: 恢复执行（Temporal）
  C-->>L: handoff_ack(newEpoch)
  L->>L: 进入 DELEGATED，拒绝旧 epoch
```

### 10.3 上下文回源

```mermaid
flowchart LR
  A[源宿主] -->|summary + refs| P[TaskPackage]
  P -->|对象存储| B[目标宿主]
  B -->|context.fetch(slice, 授权后)| A
```

## 11. 与现有文档接入

- [local-connector.md](local-connector.md)：工具桥、审批、事件。
- [durable-runtime.md](durable-runtime.md)：云端宿主用 Temporal 承载。
- [event-protocol.md](event-protocol.md)：事件 seq 由云端分配。
- [data-model.md](data-model.md)：新增 host/handoff/context/memory 表。
- [security.md](security.md)：租户隔离、授权、删除传播。
- [roadmap.md](roadmap.md)：P2 交付。
- [protocol.md](protocol.md)：消息契约与 TaskPackage Schema。

## 12. 已定决策

| # | 决策 | 结论 |
|---|---|---|
| 1 | 用户画像权威位置 | **本地默认**；云端仅在显式授权下持只读镜像 |
| 2 | 记忆镜像 | **默认关闭**，按任务显式授权 |
| 3 | 历史回源 | 仅同租户 + 用户授权 + 有审计 |
| 4 | TaskPackage 携带原始文件 | **只带引用**，大对象按需拉取 |
| 5 | 交接二次确认 | 手动交接需确认；策略触发可自动但可回滚 |