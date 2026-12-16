# 项目开发规划（4 期）

> 工程执行版（按 RFC 拆解、含里程碑与质量门禁）见 [技术开发规划](dev-plan.md)。

## 0. 两端定位

本项目（ai_agent）是**云端 Agent**，与本地 Agent（hzb_qoder）配合形成"本地 + 云端"混合形态。

| 能力 | 本地 hzb_qoder | 云端 ai_agent |
|---|---|---|
| LLM 推理 | 本地/自带模型 | 云端托管模型 |
| 持久化执行 | 进程内 + 轻量持久化 | Temporal 天级 durable 执行 |
| 本地文件 / 浏览器登录态 / 桌面 | ✅ 直接 | 经 Local Connector 间接调用 |
| 远程 MCP / 共享工具 | 可直接或经云 | MCP Gateway 统一治理 |
| 多租户 / 配额 / 审计 | ❌ | ✅ |
| 定时无人值守 / 长任务 | 受限 | ✅ |
| Skill | 本地 SKILL.md | 云端 Skill Registry（第 3 期） |
| 记忆 | memory.db | 云端 Memory（第 3 期） |
| 事件协议 | 自有 | 统一 SSE schema（第 2 期对齐） |

**核心原则**：云端负责"长时、可靠、多租户、可编排"；本地负责"用户上下文、本地能力、隐私数据"。两者通过 **Local Connector 协议** 和 **统一事件协议** 协作。

## 1. 分期总览

| 期 | 周期参考 | 目标 | 核心交付 | 退出标准 |
|---|---|---|---|---|
| **P1 MVP** | 4–6 周 | 云端 durable 内核跑通 | Temporal+MySQL、执行 API、单 Agent Loop、远程 MCP、SSE、HITL、最小上下文治理 | 一条执行能调用真实 MCP 工具、流式出事件、可暂停/恢复/取消、崩溃可恢复 |
| **P2 本地协同 + 多 Agent** | 4–6 周 | 云端能驱动本地能力 | Local Connector（出站连接、设备配对、本地工具经 MCP 暴露）、DAG 多 Agent、审批桥接、事件协议对齐 | 云端任务能读写配对设备的受限工作区、DAG 并发执行并汇总、本地/云端事件可统一渲染 |
| **P3 Skill + 记忆 + 调度** | 4–6 周 | 长时无人值守与能力复用 | 云端 Skill Registry、逐步披露注入、脚本沙箱；上下文压缩 + 分层记忆；cron 调度 + 补跑；预算/用量记账 | 定时任务无人值守跑通；Skill 可启用/注入/执行脚本；长任务上下文不爆窗；预算可查询 |
| **P4 评估 + 加固 + 发布** | 4–6 周 | 生产就绪 | 黄金评估集、安全加固（SSRF/沙箱/IDOR/工具指纹）、可观测性看板、备份与灾难恢复、滚动升级、压测 | 通过安全与故障注入验收；评估集回归；RPO/RTO 演练成功；灰度发布 |
| **A 个人助理** | 横切 P2–P4 | 常驻主动助理 | Event Inbox、目标/承诺、提醒、草稿、插件/MCP 接入 | 事件驱动 + 定时主动推进，默认建议级（L1） |

## 2. P1：MVP（云端 durable 内核）

**目标**：验证"云端持久化 Agent"端到端可用，不追求功能全，只追求闭环可靠。

**范围**：
- Temporal + MySQL 基础设施与 SDK 接入。
- 执行创建 API + Dispatcher 补投 + Temporal Client。
- 单 Root Workflow：understand → plan → agent loop → aggregate。
- LLM activity（OpenAI 兼容）+ 远程 MCP（streamable HTTP）activity。
- SSE 事件流 + 断线重放（MySQL outbox + Redis，Redis 可降级）。
- HITL（signal 输入）、暂停/恢复/取消。
- 最小上下文治理：token 预算、历史裁剪、工具大结果转存 + 摘要。
- 幂等：请求幂等键、稳定 workflow ID、activity 幂等账本。
- 最小可观测：结构化日志、关键指标、trace 字段。

**非目标**：Local Connector、DAG 多 Agent、Skill、长期记忆、cron 调度、多租户计费、可视化编辑器。

详见 [MVP 技术文档](mvp.md)。

## 3. P2：本地协同 + 多 Agent

**目标**：云端任务能安全调用本地能力，并支持 DAG 并发。

**Local Connector 设计**：
- hzb_qoder 内置 Connector，**出站** `wss` 连接云端，不在本地开入站端口（NAT 友好）。
- 设备配对：用户在云端/桌面完成配对，拿到短期 token，存 OS Keychain；连接时校验租户与设备绑定。
- 能力注册：设备上报受限工具清单（`device.fs.*`、`device.browser.*`、`device.shell.exec`）及指纹。
- 云端把设备视为受限 MCP Server：`mcp:device:{device_id}:{tool}`，由 MCP Gateway 路由到 Device Gateway，再经 Connector 下发执行。
- 审批：有副作用工具默认要求**本地桌面确认**（或云端策略允许的自动批准），批准结果回传。
- 安全：配对令牌（mTLS 后置）、按设备工具白名单、工具指纹变更重确认、消息大小上限、限流、审计、断线等待/超时降级。

**多 Agent**：
- DAG 节点 = Temporal 子工作流；父工作流负责就绪计算、并发上限、汇总、取消传播。
- 子 Agent 上下文隔离；叶子证据 vs 委派包装证据区分。

**事件对齐**：hzb_qoder 的桌面 UI 能消费云端 SSE，统一事件 schema。

详见 [Local Connector 对接规范](local-connector.md)（设备配对、工具映射、协议、审批、恢复、数据边界）；执行归属、交接与上下文/记忆交换见 [云+本地运行规范](cloud-local-runtime.md)；双端联合开发与协调见 [双端联合开发规范](joint-development.md)。

## 4. P3：Skill + 记忆 + 调度

**Skill**：
- 云端 `skills` 表（租户隔离、content hash、版本、脚本清单）。
- `SKILL.md` 受限 YAML 子集解析、校验、启停。
- 渐进披露注入 + 预算（超预算整块跳过）；`<untrusted_skill>` 围栏。
- 脚本作为沙箱 activity，默认无网络、固定 cwd、需 `script-exec` 权限与审批。

**记忆与上下文**：
- 分层记忆：会话历史 / 用户画像（只读）/ 项目记忆 / 语义召回（可选）。
- 上下文压缩：L1 截断、L2 摘要、L3 归档；丢序可审计。
- 画像写权归人，模型只读，防自污染。

**调度与预算**：
- Temporal Schedule + occurrence 去重 + 补跑。
- token/工具/存储用量记账与参考额度；超额度告警但不中断交付。

## 5. P4：评估、加固与发布

- **评估**：黄金任务集 + 回归门禁（"跳过≠通过"）；失败样本沉淀。
- **安全**：SSRF、工具投毒指纹、沙箱逃逸、跨租户 IDOR、路径穿越、Webhook 重放。
- **可观测**：执行/步骤/工具/token 看板；outbox lag；告警下钻。
- **可靠性**：崩溃注入、多 Worker、Redis 清空、Temporal 重启、备份恢复演练。
- **运维**：滚动升级（Build ID 版本化）、扩缩容、灾难恢复。
- **发布**：灰度、回滚、旧系统只读下线。

## 5.5 横切轨道：个人助理（A0–A4）

在平台之上提供**常驻、事件驱动、可主动推进**的个人助理：接入插件与 MCP，监听 IM/邮件/日历/Webhook/本地事件，主动提醒、起草与推进。

| 阶段 | 交付 |
|---|---|
| A0 | event_inbox / goals / commitments / preferences + 事件 schema |
| A1 | Webhook + cron；到期提醒、草稿+审批；可插拔通知路由（Web 内置 / hzb_qoder 配置开启 / 插件渠道通常 IM）；L1 |
| A2 | 连接能力框架（用户配置后启用）；邮箱接入（IMAP/OAuth）、日历、GitHub；跟进、Watch；L2 |
| A3 | 事件触发建任务、跨源关联、本地事件、L3 低风险自动 |
| A4 | 防打扰策略、抽取准确率评估、用户反馈闭环 |

默认自主等级 **L1（建议）**；对外发送默认只起草、需审批。详见 [个人助理规划](personal-assistant.md)。

> 进度：A0、A1 核心已在 P1 落地（事件入箱/路由/承诺/草稿、飞书 Webhook 自动处理、巡检、提醒推送、静默时段与日上限）。按 2026-12-16 口径：通知渠道待从单一飞书机器人改造为可插拔路由；早报/日报不做为助理交付项，由定时任务配置；剩余 A2 连接能力（邮箱接入等，用户配置后开启）、A4 反馈评估闭环。

## 6. 依赖与关键路径

```text
P1 durable 内核
  └─> P2 Local Connector / DAG（依赖 P1 的 MCP + 事件 + HITL）
        └─> P3 Skill / Memory / Scheduler（依赖 P2 的上下文与工具治理）
              └─> P4 Eval / Hardening / Release
```

关键路径上的高风险项：
1. Temporal 版本化与确定性纪律（P1 就要立规矩）。
2. Local Connector 的安全边界（P2 最大风险）。
3. 上下文/token 治理（P3 决定长任务能否成型）。
4. 外部副作用幂等（贯穿四期）。

## 7. 风险

| 风险 | 影响 | 对策 |
|---|---|---|
| Temporal 运维复杂度 | 部署/排障成本上升 | Compose 起步、托管可选、运维手册先行 |
| MySQL 无 RLS | 租户隔离降级 | 应用层强制 + 复合键 + 静态检查 + IDOR 测试 |
| 本地设备不可信 | 数据泄露/越权 | 最小工具白名单、本地审批、指纹、审计 |
| 长任务上下文爆窗 | 质量下降/失败 | P1 起就做预算与裁剪，P3 补压缩 |
| 外部副作用重复 | 重复扣费/误操作 | 幂等键 + 去重账本 + 结果未知人工介入 |

## 8. 里程碑验收

- **P1**：`create execution → MCP 工具调用 → SSE 事件 → 结果`；kill -9 Worker 后恢复不重跑已完成 activity。
- **P2**：配对设备后，云端任务在受限工作区读写成功；DAG 并发 ≤ 上限；取消父任务传播到子任务。
- **P3**：定时任务无人值守；Skill 注入与脚本执行受控；长任务上下文预算生效。
- **P4**：安全与故障注入全绿；评估集回归通过；备份恢复演练达标。