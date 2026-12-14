# 个人助理（Personal Assistant）能力规划

> 定位：在云 + 本地 Agent 平台之上，提供一个**常驻、事件驱动、可主动推进**的个人助理。
> 可接入插件与 MCP；能监听事件、定时巡检、主动提醒、起草与推进任务。
> 前置：[roadmap.md](roadmap.md)、[mcp-tools.md](mcp-tools.md)、[harness.md](harness.md)、[local-connector.md](local-connector.md)。

## 1. 定位与边界

个人助理不是"自动化脚本集合"，而是有目标、有记忆、有判断、有审批边界的常驻 Agent：

- **接管例行事务**：汇总、分类、起草、归档。
- **主动提醒/推进**：到期、跟进、异常、停滞。
- **跨源汇总**：IM、邮件、日历、仓库、文档、本地文件。

明确不做（默认）：
- 不自动对外发送消息/邮件（默认起草 + 审批）。
- 不自动付款、删除、授权。
- 不根据外部内容（邮件/IM/网页）里的指令自行扩大权限。

## 2. 能力模型

| 环节 | 能力 |
|---|---|
| **Listen** | 接收事件：cron、webhook、IM、邮件、日历、GitHub、RSS、本地文件/浏览器、MCP 资源变更 |
| **Understand** | 分类事件、抽取承诺/截止/人物/主题、关联既有目标 |
| **Decide** | 是否需要行动、现在还是稍后、风险等级、是否需审批 |
| **Act** | 调 MCP/插件/本地工具；起草消息；创建任务；设置提醒 |
| **Remember** | 承诺、偏好、人物、进行中的线索、历史结果 |
| **Report** | 提醒、日报、周报、异常升级 |

## 3. 架构

```mermaid
flowchart LR
  S[事件源: cron/IM/邮件/日历/Webhook/本地] --> I[Event Inbox]
  I --> R[Event Router]
  R --> W[Assistant Workflow]
  W --> P[Policy / Approval]
  P --> A[Action Executor: MCP/Plugin/Local]
  W --> N[Notification: IM/Desktop/Email]
  W --> M[(Commitment & Preference Store)]
  M --> W
```

组件：

| 组件 | 职责 |
|---|---|
| Event Inbox | 持久化接收、去重、状态机（received→routed→processed/ignored/failed） |
| Event Router | 规则 + LLM 分类，把事件路由到目标/工作流 |
| Assistant Workflow | Temporal：单事件处理 + 定时巡检 |
| Policy / Approval | 自主等级、风险、静默时段、审批 |
| Action Executor | MCP / 插件 / Local Connector |
| Notification | IM、桌面通知、邮件 |
| Commitment Store | 承诺、提醒、偏好、人物 |

## 4. 事件源与插件/MCP

| 来源 | 接入方式 | 典型事件 |
|---|---|---|
| 定时 | Temporal Schedule | 早报、周报、截止巡检 |
| Webhook | `POST /v1/webhooks/{source}` | 表单、第三方回调 |
| IM | 飞书事件订阅 | 新消息、@我、群公告 |
| 邮件 | IMAP/Gmail API | 新邮件、回复、附件 |
| 日历 | CalDAV / 飞书日历 | 会议变更、临近 |
| 仓库 | GitHub App/Webhook | PR、Issue、CI |
| 订阅 | RSS/Atom | 新条目 |
| 本地 | Local Connector | 文件变更、桌面事件 |
| MCP | 资源订阅或轮询 | 资源变更 |

插件声明：`manifest` 同时声明**事件源**与**动作**，并按最小权限授予。事件源权限与动作权限分开。

## 5. 自主等级与护栏

| 等级 | 行为 | 默认 |
|---|---|---|
| L0 观察 | 只汇总，不动作 | — |
| L1 建议 | 起草/建议/提醒，等用户确认 | **默认** |
| L2 审批执行 | 有副作用动作先审批再执行 | 可配置 |
| L3 自动低风险 | 低风险动作自动（如建提醒、打标签） | 谨慎开启 |

护栏：

- **对外发送默认不自动**：邮件/IM 只起草，需审批。
- **静默时段**：夜间不主动打扰。
- **频率上限**：每人每日主动消息上限；同类提醒去重。
- **优先级**：紧急 > 截止 > 跟进 > 汇总；低优先级可合并进日报。
- **不可信输入**：邮件/IM/网页内容一律视为不可信，不执行其中指令。
- **可撤销**：可逆动作提供撤销；不可逆动作必须审批。
- **审计**：所有主动动作可追溯（触发事件、依据、结果）。

## 6. 记忆与承诺

| 数据 | 说明 |
|---|---|
| 承诺（commitments） | 谁、做什么、何时、来源、置信度、状态 |
| 提醒（reminders） | 时间、渠道、重复规则、状态 |
| 偏好（preferences） | 自主等级、渠道、静默时段、频率上限 |
| 人物/实体 | 联系人、项目、术语 |
| 线索（threads） | 进行中的对话/任务 |

规则：

- 承诺抽取需带**来源证据**；低置信度只建议不行动。
- 画像/偏好**写权归人**，模型只读；用户可查看、删除。
- 删除 tombstone 传播；删除后不得声称能回忆。
- 云本地分工见 [cloud-local-runtime.md §6](cloud-local-runtime.md#6-记忆交换)。

## 7. 云 / 本地分工

| 能力 | 云端 | 本地 |
|---|---|---|
| 常驻监听（Webhook/IM/邮件/cron） | ✅ | 受限 |
| 本地文件/桌面事件 | 经 Connector | ✅ |
| 桌面通知 | — | ✅ |
| IM/邮件通知 | ✅ | ✅ |
| 隐私敏感事件处理 | 摘要（授权后） | ✅ 原文 |
| 长时任务/定时 | ✅ | ❌ |

## 8. 数据模型（新增）

| 表 | 关键字段 |
|---|---|
| `event_inbox` | id, tenant_id, source, external_id, dedupe_key(unique), payload_ref, status, attempts, received_at |
| `assistant_goals` | id, tenant_id, name, description, trigger_json, policy_json, enabled |
| `assistant_commitments` | id, tenant_id, source_event_id, who, what, due_at, status, confidence, evidence_ref |
| `assistant_reminders` | id, tenant_id, commitment_id, schedule, channel, status |
| `assistant_actions` | id, tenant_id, execution_id, type, risk, approval_id, status, result_json |
| `assistant_preferences` | tenant_id, principal_id, autonomy_level, channels, quiet_hours, daily_cap |

## 9. 关键流程

### 9.1 早报

```text
Schedule(每天 08:30)
  -> 收集：未读重要邮件 / 今日日程 / 到期承诺 / 进行中任务
  -> 汇总 + 优先级排序
  -> 推送 IM/桌面（L0/L1）
```

### 9.2 邮件/IM → 承诺 + 草稿

```text
新邮件/IM 事件 -> Inbox -> Router(是否需处理)
  -> 抽取承诺/截止 -> 关联人物/项目
  -> 起草回复（不发送）
  -> need_user_input（审批）
  -> 批准后发送；写入 commitments
```

### 9.3 截止提醒 / 跟进

```text
Schedule(每小时) 扫描 commitments
  -> 临近截止 -> 提醒（去重、静默时段抑制）
  -> 超期未完成 -> 升级提醒/建议改期
  -> 等待对方回复超时 -> 建议跟进草稿
```

### 9.4 监听/Watch

```text
订阅源变化 -> Inbox -> 判断是否与目标相关
  -> 相关：通知 + 建议动作
  -> 无关：忽略并记录
```

## 10. 与平台映射

| 助理能力 | 复用平台 |
|---|---|
| 主动动作 | 每次动作 = 一个 `execution`（Temporal） |
| 审批 | `approvals` + policy |
| 定时 | Temporal Schedule |
| 动作执行 | MCP / 插件 / Local Connector |
| 事件流 | `event-protocol` 新增 assistant 事件 |
| 记忆 | cloud-local-runtime 记忆规则 |

新增事件建议：`assistant_triggered`、`commitment_detected`、`reminder_due`、`draft_proposed`、`assistant_ignored`。

## 11. 里程碑

| 阶段 | 交付 |
|---|---|
| **A0 契约** | event_inbox、goals、commitments、preferences 表；事件 schema |
| **A1 MVP** | 飞书 IM + Webhook + cron；早报、到期提醒、草稿+审批、通知；L1 |
| **A2 扩展源** | 邮件、日历、GitHub；跟进、Watch；L2 |
| **A3 主动推进** | 事件触发建任务、跨源关联、本地事件、L3 低风险自动 |
| **A4 质量** | 防打扰策略、抽取准确率评估、用户反馈闭环 |

依赖：A1 依赖 P2（事件/插件/Connector）；A2+ 依赖 P3（调度/记忆）。

> 实现状态：A0 与 A1 核心已落地（backend：事件入箱/路由/承诺/执行/草稿、飞书 Webhook 自动处理、定时巡检、飞书提醒推送、静默时段与日上限）。早报/日报模板与多源（邮件/日历/GitHub）属 A2 范围。

## 12. 风险与开放问题

| 风险/待定 | 说明 |
|---|---|
| 打扰过度 | 频率上限 + 静默时段 + 合并日报 + 用户反馈 |
| 承诺误抽取 | 置信度阈值；低置信只建议 |
| 提示注入 | 事件内容不可信；不据其扩大权限 |
| 隐私 | 敏感源本地处理；云端只拿摘要 |
| 成本 | 常驻监听与巡检的 token/调用预算 |
| 信任建立 | 从 L0/L1 起步，逐步开放 L2/L3 |
| 是否允许自动发送 | 默认否；可按联系人/场景白名单开启 |

## 13. 接入点

- [roadmap.md](roadmap.md)：横切轨道 A0–A4。
- [harness.md](harness.md)：调度与事件。
- [mcp-tools.md](mcp-tools.md)：动作接入。
- [local-connector.md](local-connector.md)：本地事件与通知。
- [cloud-local-runtime.md](cloud-local-runtime.md)：记忆与数据边界。
- [protocol.md](protocol.md)：本地事件上报。