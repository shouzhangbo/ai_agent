# 技术开发规划（4 期）

> 依据：[technical-design.md](technical-design.md) 与 [rfc/](rfc/README.md)。
> 实时进度与任务清单见 [progress.md](progress.md)（每完成一项需更新）。
> 原则：每期可独立交付与验收；按 RFC 落地；测试点即验收用例；契约先行。

## 1. 规划原则

1. **先内核后协同**：先把云端 durable 内核跑通，再接本地。
2. **契约先行**：P1 末冻结 protocol v1.0，P2 才做双端联调。
3. **每期可验收**：每期有明确退出标准与测试门禁（`T-xx`）。
4. **助理横切**：个人助理 A0–A4 随 P1–P4 分步交付，不单独成期。
5. **默认保守**：有副作用先审批；助理默认建议级。

## 2. 4 期总览

| 期 | 周期 | 目标 | RFC 范围 | 退出标准 |
|---|---|---|---|---|
| **P1 云端内核** | 6 周 | durable 执行闭环 | 13,02,03,04,05,06,07,10,01,08(MCP),12(A0-A1) | 执行→MCP→SSE→HITL；崩溃恢复；契约 v1.0 冻结 |
| **P2 本地协同** | 6 周 | 云端驱动本地 + 多 Agent | 18,09,15,16,17,04(child),06(multi),11(ref) | 工具桥/审批/交接；DAG 并发；双端一致性 |
| **P3 能力层** | 6 周 | Skill + 上下文/记忆 + 调度 + 预算 | 08(skill),11,07(scheduler/budget),06(context),13(新表),12(A1 运营完善) | Skill 注入/脚本；上下文压缩；cron；预算；早报模板/渠道完善 |
| **P4 加固发布** | 6 周 | 生产就绪 + 助理完善 | 14,13(DR),02(hardening),07(recovery),12(A2–A4) | 安全/故障注入；评估回归；RPO/RTO；灰度发布 |

## 3. 分阶段计划

### P1 云端 durable 内核（第 1–6 周）

- **目标**：一条执行能调远程 MCP、流式出事件、暂停/恢复/取消、崩溃恢复。
- **RFC**：13 数据 → 02 认证 → 03 执行 → 04 工作流 → 05 Activity → 06 Runtime（最小）→ 07 Harness（最小）→ 10 事件 → 01 接入 → 08 MCP（只读）→ 12（A0 助理表 + 事件 schema）。
- **工作项**：
  - W1：Compose（Temporal/MySQL/Redis/MinIO）、Alembic、健康检查。
  - W2：认证/租户、创建执行、Dispatcher、Temporal 接入、空 Root Workflow。
  - W3：LLM Activity、单 Agent 工具循环、最小上下文预算。
  - W4：MCP Gateway（register/list/call）、outbox+relay、SSE 重放。
  - W5：HITL signal、pause/resume/cancel、幂等账本、错误模型。
  - W6：崩溃恢复测试、可观测、契约 v1.0 评审冻结、**A0 助理表/事件 schema + A1（入箱/路由/承诺/草稿、飞书 Webhook 自动处理、定时巡检、提醒推送、静默时段与日上限）**。
- **里程碑**：M1.1 执行可创建；M1.2 能调 MCP；M1.3 SSE 可重放；M1.4 恢复通过；M1.5 契约冻结；M1.6 A0+A1 助理链路可演示（入箱→路由→承诺/执行/草稿→巡检→提醒/静默）。
- **验收**：T-01/02/03/04/05/06/10 核心；kill -9 恢复不重跑。
- **风险**：Temporal 确定性、MySQL TEXT 唯一索引、上下文爆窗。

### P2 本地协同 + 多 Agent（第 7–12 周）

- **目标**：云端任务能安全调用本地能力；DAG 并发；执行可交接。
- **RFC**：18 契约 → 09 设备 → 15 Connector → 16 本地工具 → 17 本地 UI → 04 child workflow → 06 multi-agent → 11 引用。
- **工作项**：
  - W7：contracts schema + ts/py codegen + fixtures + mock-cloud/mock-local。
  - W8：Connector 出站 wss、注册、心跳、outbox。
  - W9：工具桥 `local_tool_call`、审批桥、指纹。
  - W10：DAG 子工作流、并发上限、汇总、取消传播。
  - W11：交接 TaskPackage + epoch 栅栏 + 回滚。
  - W12：事件对齐、双端 e2e、兼容矩阵。
- **里程碑**：M2.1 契约可生成；M2.2 工具桥通；M2.3 DAG 并发；M2.4 交接可回滚。
- **验收**：T-09/15/16/17/18；旧 epoch 被拒；审批漂移零副作用。
- **风险**：本地安全、脑裂、契约漂移。
- **进度**：W7–W12 已完成（契约、设备网关、独立 Device Gateway 服务 + `local_tool_call`、DAG 子工作流、交接 TaskPackage/epoch、版本兼容与事件映射）；双端 e2e 待真实栈。

### P3 能力层（第 13–18 周）

- **目标**：可复用能力与长时运行：Skill、上下文/记忆、调度、预算；助理 A1 运营完善。
- **RFC**：08 Skill → 11 上下文/记忆 → 07 Scheduler/Budget → 06 Context → 13 新表 → 12 A1 运营完善。
- **工作项**：
  - W13：Skill Registry（解析/校验/启停）+ 渐进披露注入。
  - W14：上下文压缩（L1/L2）+ 画像/承诺 + 删除传播。
  - W15：Temporal Schedule + occurrence + 补跑。
  - W16：预算/用量记账 + 硬上限。
  - W17：助理 A1 运营完善（早报/日报模板、通知渠道重试、飞书事件订阅加固）。
  - W18：集成测试、长任务回归、文档。
- **里程碑**：M3.1 Skill 可注入；M3.2 上下文不爆窗；M3.3 定时无人值守；M3.4 助理早报/渠道完善。
- **验收**：T-08/T-11、调度、预算、T-12；长任务 64 步不爆窗。
- **风险**：上下文质量、记忆隐私、助理打扰。
- **进度**：Skill（含容器沙箱）、上下文预算/记忆、预算强控、cron 调度、A1 早报已完成；真实镜像执行待环境。

### P4 加固发布 + 助理完善（第 19–24 周）

- **目标**：生产就绪；安全/评估/DR；助理 A2–A4。
- **RFC**：14 运维 → 13 DR → 02 加固 → 07 恢复 → 12 A2–A4。
- **工作项**：
  - W19：安全加固（SSRF/沙箱/IDOR/工具指纹）。
  - W20：评估集 + 回归门禁 + 可观测看板。
  - W21：备份/DR 演练、滚动升级（Build ID）、压测。
  - W22：助理 A2（邮件/日历/GitHub、跟进、Watch）。
  - W23：助理 A3/A4（事件建任务、本地事件、防打扰、反馈）。
  - W24：灰度发布、回滚演练、文档收口。
- **里程碑**：M4.1 安全全绿；M4.2 评估回归；M4.3 DR 达标；M4.4 灰度上线。
- **验收**：T-02/07/14、故障注入、RPO/RTO、评估集。
- **风险**：评估成熟度、加固范围蔓延。
- **进度**：URL/路径安全校验、租户隔离测试、审计日志、Webhook 签名、golden 评估基线 + eval runner、A2 Webhook、Prometheus 指标与 Grafana 看板、备份/DR/压测脚本、灰度方案已完成；真实演练与灰度执行待做。

## 4. 并行工作流与角色

| 工作流 | 负责 | 参与期 |
|---|---|---|
| 平台后端 | Temporal/API/数据 | P1–P4 |
| Agent 智能 | Runtime/Context/Memory/Tools | P1–P3 |
| 本地/前端 | hzb_qoder Connector/UI | P2–P4 |
| 助理 | Event Inbox/Router/提醒 | P1(A0)–P4 |
| SRE/安全 | 部署/加固/DR | P1, P4 |
| QA/评估 | 测试/评估集 | P1–P4 |

## 5. 关键路径与依赖

```text
P1 云端内核 ──► P2 契约/Connector/交接 ──► P3 Skill/记忆/调度 ──► P4 加固发布
      │                  │                         │
      └─ A0+A1 已完成     └─ A1 运营/早报           └─ A2 多源 ─► A3–A4 主动/防打扰
```

关键路径风险：Temporal 版本化（P1）、本地安全（P2）、上下文治理（P3）、安全与评估（P4）。

## 6. 时间线

```mermaid
gantt
  title 4 期开发时间线
  dateFormat YYYY-MM-DD
  section P1 云端内核
  数据/认证/执行       :p1a, 2026-12-15, 14d
  工作流/Activity/SSE  :p1b, after p1a, 14d
  恢复/契约冻结        :p1c, after p1b, 14d
  section P2 本地协同
  契约/Connector       :p2a, after p1c, 14d
  工具桥/审批/交接     :p2b, after p2a, 14d
  DAG/事件对齐         :p2c, after p2b, 14d
  section P3 能力层
  Skill/上下文/记忆    :p3a, after p2c, 14d
  调度/预算/助理A1     :p3b, after p3a, 28d
  section P4 加固发布
  安全/评估/DR         :p4a, after p3b, 28d
  助理A2-A4/灰度       :p4b, after p4a, 14d
```

## 7. 工作量与团队

| 期 | 人周（参考） | 并行度 |
|---|---:|---|
| P1 | 18 | 3 人 |
| P2 | 18 | 3 人 |
| P3 | 18 | 3 人 |
| P4 | 18 | 3 人 |
| 合计 | ~72 人周 | 2–3 人 + 0.5 SRE + 0.5 QA |

## 8. 质量门禁与 DoD

每期 Definition of Done：

1. RFC 标注的 `T-xx` 测试点通过。
2. 类型检查/构建/迁移/单测/集成全绿。
3. 关键路径有失败注入用例。
4. 文档与契约同步（schema 生成无漂移）。
5. 安全审查（涉审批/沙箱/租户）通过。

## 9. 发布与灰度

- P1–P3 内网环境验证；P4 灰度。
- 云端周更；本地按桌面版本；兼容 N-1。
- 灰度按设备 cohort；能力开关 + kill switch。
- 回滚：云端回滚不要求本地回滚；本地回滚仍可通信。

## 10. 风险登记

| 风险 | 期 | 对策 |
|---|---|---|
| Temporal 确定性/版本化 | P1 | 静态检查 + Build ID + 受控实验 |
| MySQL 无 RLS/类型限制 | P1 | 应用层强制 + varchar 索引 + 测试 |
| 本地安全/脑裂 | P2 | 白名单 + 本地审批 + epoch |
| 契约漂移 | P2 | codegen 检查 + conformance |
| 上下文爆窗 | P3 | 预算 + 裁剪 + 压缩 |
| 助理打扰/误抽取 | P3–P4 | 置信度 + 静默 + 日上限 |
| 评估成熟度 | P4 | 黄金集 + 回归门禁 |

## 11. 与现有文档关系

- 产品路线：[roadmap.md](roadmap.md)
- 总纲：[technical-design.md](technical-design.md)
- 模块契约：[rfc/README.md](rfc/README.md)
- 平台内核：[mvp.md](mvp.md)、[durable-runtime.md](durable-runtime.md)
- 云本地：[local-connector.md](local-connector.md)、[cloud-local-runtime.md](cloud-local-runtime.md)
- 助理：[personal-assistant.md](personal-assistant.md)