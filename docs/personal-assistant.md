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
| **Report** | 提醒、异常升级、摘要；**经可插拔通知路由投递**（Web / hzb_qoder / 插件渠道） |

## 3. 架构

```mermaid
flowchart LR
  S[事件源: cron/IM/邮件/日历/Webhook/本地] --> I[Event Inbox]
  I --> R[Event Router]
  R --> W[Assistant Workflow]
  W --> P[Policy / Approval]
  P --> A[Action Executor: MCP/Plugin/Local]
  W --> N[Notification Router]
  N --> WEB[Web 通知中心]
  N --> HQ[hzb_qoder 桌面端（配置开启）]
  N --> PCH[插件渠道（通常 IM）]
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
| Notification Router | 按偏好路由到 Web 通知中心、hzb_qoder（配置开启）、插件渠道（通常 IM）；投递记录与重试 |
| Commitment Store | 承诺、提醒、偏好、人物 |

## 4. 事件源与插件/MCP

| 来源 | 接入方式 | 典型事件 |
|---|---|---|
| 定时 | Temporal Schedule | 用户自配定时任务（到期巡检、摘要等；不再内置早报/日报） |
| Webhook | `POST /v1/webhooks/{source}` | 表单、第三方回调 |
| IM | 飞书事件订阅 | 新消息、@我、群公告 |
| 邮件 | IMAP / OAuth 邮箱连接（**用户配置并开启后**） | 新邮件、回复、附件 |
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
- **优先级**：紧急 > 截止 > 跟进 > 汇总；低优先级可合并为摘要后投递。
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
| 桌面/hzb_qoder 通知 | 经 Gateway 推送（需本地配置开启） | ✅ 展示与免打扰 |
| 通知渠道 | Web 内置、hzb_qoder 内置、插件渠道（通常 IM） | 插件渠道/本地配置 |
| 隐私敏感事件处理 | 摘要（授权后） | ✅ 原文 |
| 长时任务/定时 | ✅ | ❌ |

## 7.1 通知渠道（不限定单一 IM）

通知不绑定某个 IM，统一由 `NotificationRouter` 按渠道适配器投递：

| 渠道类型 | 来源 | 启用方式 | 说明 |
|---|---|---|---|
| `web` | 本项目 Web 内置 | 租户/用户默认开启（可在偏好关闭） | 写入通知中心，Web 通过轮询/SSE 实时展示，支持已读/未读 |
| `hzb_qoder` | 本地 Connector/Device Gateway 内置 | 用户在 hzb_qoder 设置中明确打开"接收云端通知" | 云端下发 `notify` 事件，本地决定桌面通知/静默；回执投递结果 |
| `plugin` | 插件 manifest 声明的通知/动作能力（通常为 IM，如飞书、企业微信） | 用户配置插件凭据并启用该渠道 | 飞书机器人只是其中一个插件渠道实现，不再是唯一内置通道 |

约束：

- 偏好中的 `channels` 记录已启用渠道列表与路由规则；未配置/未开启的渠道不投递。
- 每次通知生成 `assistant_notifications` 投递记录，按渠道记录 `pending/sent/skipped/failed`、重试次数与错误；单渠道失败不影响其他渠道。
- 去重键 + 静默时段 + 日上限在路由层统一计算；合并摘要后可投递到任一已启用渠道。
- Web 与 hzb_qoder 渠道自动获得内容与校验；插件渠道走插件权限与审批，凭据只存引用。

## 7.2 连接能力（用户配置后开启）

邮箱、日历、GitHub 等外部源按"**连接能力**"开发，不在未配置时后台拉取：

| 连接类型 | 接入方式 | 启用条件 |
|---|---|---|
| 邮箱 | IMAP/SMTP 或 OAuth 邮箱 API（Gmail/Outlook 等） | 用户配置邮箱凭据/授权并显式开启；配置前仅支持入站 Webhook/manual |
| 日历 | CalDAV / OAuth 日历 API | 用户连接并选择日历后开启 |
| GitHub | GitHub App/Webhook + OAuth API | 用户安装/授权并开启 |

- 连接记录保存在 `capability_connections`：按租户+用户隔离，凭据只存加密引用；状态 `unconfigured/connected/disabled/error`，带增量同步 `cursor`。
- 未开启时不轮询、不入箱、不产生事件；开启后按增量游标拉取或接收推送并归一化进 Event Inbox，按外部 message id 去重。
- 开启连接是一次显式动作，写审计；断开/撤销后停止同步并清理订阅。

## 8. 数据模型（新增）

| 表 | 关键字段 |
|---|---|
| `event_inbox` | id, tenant_id, source, external_id, dedupe_key(unique), payload_ref, status, attempts, received_at |
| `assistant_goals` | id, tenant_id, name, description, trigger_json, policy_json, enabled |
| `assistant_commitments` | id, tenant_id, source_event_id, who, what, due_at, status, confidence, evidence_ref |
| `assistant_reminders` | id, tenant_id, commitment_id, schedule, channel, status |
| `assistant_actions` | id, tenant_id, execution_id, type, risk, approval_id, status, result_json |
| `assistant_preferences` | tenant_id, principal_id, autonomy_level, channels, quiet_hours, daily_cap |
| `assistant_notifications` | id, tenant_id, principal_id, source_kind, source_id, title, body, priority, channel, status, attempts, last_error, dedupe_key, delivered_at, created_at |
| `capability_connections` | id, tenant_id, principal_id, kind(email/calendar/github), provider, auth_type, secret_ref, scopes, enabled, status, cursor, last_sync_at, created_at |

## 9. 关键流程

### 9.1 定时任务（不内置早报/日报）

```text
用户/运维在调度器中配置 Schedule（cron + prompt/动作 + 目标通知渠道）
  -> 触发 execution 或巡检动作
  -> 结果按 NotificationRouter 投递到 Web / hzb_qoder / 插件渠道
```

早报/日报不单独做成助理功能，直接通过既有定时任务配置即可；`/v1/assistant/brief` 保留为演示/可选接口，不再扩展。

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

### 9.5 通知投递

```text
提醒/建议/草稿事件 -> NotificationRouter
  -> 读取偏好（已启用渠道、静默、上限、去重）
  -> 写入 assistant_notifications（按渠道多行）
  -> Web 通知中心 / Gateway->hzb_qoder / 插件渠道适配器
  -> 回写 sent/failed/skipped，失败按渠道退避重试
```

### 9.6 邮箱连接与接入

```text
用户配置邮箱连接（IMAP/OAuth）并开启
  -> 保存 secret_ref 与 cursor
  -> 增量拉取/推送 -> 归一化 -> Event Inbox（按 message-id 去重）
  -> Router 判断承诺/草稿（同 9.2）
未配置或未开启：不拉取、不入箱
```

## 10. 与平台映射

| 助理能力 | 复用平台 |
|---|---|
| 主动动作 | 每次动作 = 一个 `execution`（Temporal） |
| 审批 | `approvals` + policy |
| 定时 | Temporal Schedule（早报/日报直接由定时任务配置） |
| 动作执行 | MCP / 插件 / Local Connector |
| 通知 | `NotificationRouter` + 渠道适配器（Web / hzb_qoder / 插件） |
| 外部连接 | `capability_connections`（邮箱/日历/GitHub，配置后开启） |
| 事件流 | `event-protocol` 新增 assistant 事件 |
| 记忆 | cloud-local-runtime 记忆规则 |

新增事件建议：`assistant_triggered`、`commitment_detected`、`reminder_due`、`draft_proposed`、`assistant_ignored`、`notification_dispatched`。

## 11. 里程碑

| 阶段 | 交付 |
|---|---|
| **A0 契约** | event_inbox、goals、commitments、preferences 表；事件 schema |
| **A1 MVP** | 飞书 IM + Webhook + cron；到期提醒、草稿+审批；可插拔通知路由（Web / hzb_qoder / 插件渠道）；L1 |
| **A2 扩展源** | 连接能力框架（用户配置后启用）；邮箱接入（IMAP/OAuth）、日历、GitHub；跟进、Watch；L2 |
| **A3 主动推进** | 事件触发建任务、跨源关联、本地事件、L3 低风险自动 |
| **A4 质量** | 防打扰策略、抽取准确率评估、用户反馈闭环 |

依赖：A1 依赖 P2（事件/插件/Connector）；A2+ 依赖 P3（调度/记忆）。

> 实现状态（2026-12-16）：A0/A1 已落地，通知路由可插拔（Web 内置通知中心 / hzb_qoder 设置页打开"接收云端通知"后经 Gateway 推送 / 插件渠道含飞书插件与通用 webhook），按渠道投递记录、重试与部分失败隔离；A2 连接能力框架与邮箱 IMAP/OAuth 增量同步已实现（日历/GitHub 仅连接管理，跟进/Watch 待做）；A3 已完成；A4 反馈-评估-应用建议闭环已完成；早报/日报不纳入，改由定时任务配置。

## 12. 风险与开放问题

| 风险/待定 | 说明 |
|---|---|
| 打扰过度 | 频率上限 + 静默时段 + 合并摘要 + 用户反馈 |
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