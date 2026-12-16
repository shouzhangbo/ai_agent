# 开发进度总表

> 单一进度事实来源。**每完成一个任务都必须更新本表**（状态、证据、备注、更新时间）。
> 最后更新：2026-12-16

## 状态图例

| 状态 | 含义 |
|---|---|
| ✅ | 已完成并验证 |
| 🟡 | 已完成骨架/待真实环境验证 |
| ⬜ | 未开始 |
| ⛔ | 阻塞 |

## 总体进度

| 轨道 | 状态 | 说明 |
|---|---|---|
| P1 云端内核 | 🟡 | 代码骨架完成，52 测试通过；真实栈验收被镜像源阻塞 |
| P2 本地协同 | 🟡 | W7–W12 完成（契约/设备网关/独立服务/DAG/交接/兼容）；双端 e2e 未实跑 |
| P3 能力层 | ✅ | 完成（Skill 含容器沙箱、上下文/记忆、预算、调度）；真实镜像执行待环境；早报/日报改由定时任务配置，不作为能力层交付 |
| P4 加固发布 | 🟡 | 代码/脚本完成（安全/审计/评估 runner/指标看板/备份/压测/DR/灰度方案）；真实演练与灰度未执行 |
| 助理 A0/A1 | ✅ | 入箱/路由/承诺/执行/草稿、飞书 Webhook、巡检、提醒、静默、日上限已完成；通知路由可插拔（Web 内置 / hzb_qoder 配置开启 / 插件渠道；飞书为其中插件渠道）；早报/日报不纳入 |
| 助理 A2–A4 | 🟡 | A3 已完成；A2 连接能力框架+邮箱 IMAP/OAuth 同步已完成（日历/GitHub 仅连接管理，同步 provider 预留）；A4 反馈评估闭环已完成 |

代码规模：约 11000 行；后端测试：**228 passed, 1 skipped**（SQLite 单元/仓储 + ASGI 集成 + HTTP 分支 + Activity 层）；hzb_qoder connector 测试 12 passed，`tsc --noEmit` 与 Web GUI 构建通过。

## P1 云端内核

| # | 任务 | 状态 | 证据 | 备注 |
|---|---|---|---|---|
| P1-1 | 技术文档与 ADR | ✅ | `docs/`、`docs/adr/0001–0007` | DBOS→Temporal 迁移已记录 |
| P1-2 | Compose / Dockerfile / Makefile | ✅ | `docker-compose.yml`、`backend/Dockerfile`、`Makefile` | 未实跑（镜像源阻塞） |
| P1-3 | 配置与认证（dev/JWT） | ✅ | `backend/app/config.py`、`backend/app/auth.py`、`tests/test_auth.py` | JWT 未验签，生产需 JWKS |
| P1-4 | MySQL 模型 + Alembic | ✅ | `backend/app/models.py`、`backend/alembic/versions/0001_initial.py` | |
| P1-5 | 执行 API + Dispatcher + 幂等 | ✅ | `app/api/executions.py`、`app/repositories/executions.py`、`tests/test_recovery.py`、`tests/test_api_integration.py` | 含列表/tasks/artifacts/events history 与 ASGI 集成测试 |
| P1-6 | Temporal Workflow/Activity + Worker | ✅ | `runtime/workflows/root.py`、`runtime/workflows/task.py`、`runtime/activities/core.py`、`worker/main.py` | 含 DAG、上下文装配 activity |
| P1-7 | 真实 LLM（OpenAI 兼容） | 🟡 | `runtime/activities/llm.py`、`tests/test_llm_parse.py` | 未用真实 key 端到端验证 |
| P1-8 | 真实 MCP（JSON-RPC tools/call） | 🟡 | `runtime/activities/mcp.py`、`tests/test_mcp_parse.py` | 未接真实 MCP Server |
| P1-9 | Outbox + Relay + Redis 唤醒 SSE | 🟡 | `app/api/executions.py`、`relay/main.py` | DB 轮询兜底；Redis 集成未实跑 |
| P1-10 | HITL / 审批 | ✅ | `app/repositories/approvals.py`、`root.py`、`api/executions.py`、`tests/test_approvals.py` | |
| P1-11 | 崩溃恢复测试 | 🟡 | `tests/test_recovery.py`、`scripts/recovery_smoke.sh` | 脚本未在真实栈执行 |
| P1-12 | 契约 v1.0 冻结 | 🟡 | `docs/protocol.md`、`contracts/` | schema 已定稿，codegen 自动化未做 |

## P2 本地协同

| # | 任务 | 状态 | 证据 | 备注 |
|---|---|---|---|---|
| P2-1 (W7) | 契约 schema + TS/Py 类型 + fixtures + 一致性测试 | ✅ | `contracts/`、`backend/app/protocol/models.py`、`tests/test_protocol_contract.py` | TS/Py 为手写，非自动生成 |
| P2-2 (W8) | 设备表 + Device Gateway + WS/REST + 参考 Connector + 补传 | ✅ | `app/device/gateway.py`、`app/api/devices.py`、`0005_devices.py`、`connector/demo_connector.py`、`tests/test_device_gateway.py` | Gateway 为进程内单例 |
| P2-3 (W9) | Device Gateway 独立服务 + `local_tool_call` activity + 审批桥 | ✅ | `device_gateway/app.py`、`runtime/activities/device.py`、`tests/test_device_gateway_service.py` | 审批桥为基础版（denied 透传） |
| P2-4 (W10) | DAG 子工作流 + 并发上限 + 汇总 + 取消传播 | ✅ | `runtime/workflows/task.py`、`runtime/workflows/dag.py`、`0006_tasks.py`、`tests/test_dag.py` | 取消传播为基础版 |
| P2-5 (W11) | 交接 TaskPackage + epoch 栅栏 + 回滚 | ✅ | `app/services/handoff.py`、`app/api/handoff.py`、`0007_handoff.py`、`tests/test_handoff.py` | 交接为 API 驱动，自动接受 |
| P2-6 (W12) | 事件对齐 + 双端 e2e + 兼容矩阵 | 🟡 | `app/protocol/version.py`、`app/protocol/events.py`、`tests/test_protocol_version.py` | 兼容矩阵/事件映射完成；双端 e2e 待真实栈 |
| P2-7 | hzb_qoder TS Connector 实现 | 🟡 | `integrations/connector-ts` | 参考实现；未集成进 hzb_qoder 仓 |

## P3 能力层

| # | 任务 | 状态 | 备注 |
|---|---|---|---|
| P3-1 | Skill Registry（解析/校验/启停/渐进披露/脚本沙箱） | ✅ | `services/skills.py`、`services/skill_scripts.py`、`api/skills.py`、`0011_skill_files.py`、`tests/test_skill_scripts.py` | Docker `--network=none` 沙箱；真实镜像执行待环境 |
| P3-2 | 上下文压缩 + 分层记忆 + 删除传播 | ✅ | `services/context.py`、`services/memory.py`、`services/agent_context.py`、`0010_memory_items.py`、`tests/test_agent_context.py` | 已接入 AgentRuntime（profile/skill/memory/模型配置）；tombstone 删除 |
| P3-3 | Temporal Schedule + occurrence + 补跑 | ✅ | `services/scheduler.py`、`scheduler/main.py`、`0009_schedules.py` | 含 pause/resume/trigger/runs API；时区未应用 |
| P3-4 | 预算 / 用量记账 | ✅ | `services/budget.py`、`runtime/activities/core.py`、`tests/test_budget.py` | LLM/工具调用已校验并记账 |
| P3-5 | A1 运营完善（渠道重试） | ✅ | `services/assistant_brief.py`、`services/notification_channels.py`、`POST /v1/assistant/brief`、`tests/test_assistant_brief.py`、`tests/test_notification_channels.py` | 早报/日报不单独建设（改由定时任务配置），`/brief` 保留不再扩展；通知投递记录/重试已随多渠道路由完成 |

## P4 加固发布

| # | 任务 | 状态 | 备注 |
|---|---|---|---|
| P4-1 | 安全加固（SSRF/沙箱/IDOR/工具指纹/审计/Webhook 签名） | ✅ | `app/security/`、`services/audit.py`、`api/audit.py`、`services/webhook_security.py`、`0012_audit_logs.py`、`tests/test_security.py`、`tests/test_audit.py`、`tests/test_webhook_security.py` | 审计与 Webhook 签名已接入 |
| P4-2 | 评估集 + 回归门禁 | ✅ | `eval/golden_tasks.json`、`scripts/eval_run.py`、`tests/test_eval_fixtures.py` | runner 就绪；真实栈执行待环境 |
| P4-3 | 可观测看板 | ✅ | `/metrics`（Prometheus）、`ops/prometheus.yml`、`ops/grafana-dashboard.json`、`tests/test_metrics.py` | 看板 JSON 就绪 |
| P4-4 | 备份/DR + 滚动升级 + 压测 | ✅ | `scripts/backup_mysql.sh`、`restore_mysql.sh`、`dr_drill.sh`、`load_test.py` | 脚本就绪；未在真实栈执行 |
| P4-5 | A2 多源（邮箱接入/日历/GitHub） | ✅ | `api/webhooks.py`（github/email/calendar）、`services/connections.py`、`services/email_source.py`、`services/secrets.py`、`api/assistant.py`、`tests/test_connections.py` | Webhook 入箱 + 连接能力框架完成：邮箱 IMAP/OAuth 增量同步入箱（按 message-id 去重），未配置不可启用、未启用不同步；日历/GitHub 仅连接管理（同步 provider 预留）；scanner 周期同步 due 连接 |
| P4-6 | A3/A4 主动建任务 + 防打扰 + 反馈 | ✅ | `POST /v1/assistant/feedback`、`services/assistant_feedback.py`、`GET /v1/assistant/evaluation`、`POST /v1/assistant/evaluation/apply`、`tests/test_feedback.py` | 反馈关联目标/事件，汇总指标、评估建议与一键应用（降日上限/降级 L1/移除自动发送渠道）+ 审计 |
| P4-7 | 灰度发布 | 🟡 | `docs/release.md` | 方案就绪；灰度执行待做 |

## 助理轨道

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| A0 | 助理表 + 事件 schema | ✅ | `event_inbox/assistant_*`、`0002/0004` |
| A1 | 事件入箱 + 路由（承诺/执行/草稿） | ✅ | `assistant.process_inbox`、`tests/test_assistant_routes.py` |
| A1 | 飞书 Webhook + 自动处理 | ✅ | `app/api/webhooks.py`、`tests/test_feishu.py` |
| A1 | 定时巡检 + 提醒推送 | ✅ | `assistant_scanner.py`、`scanner/main.py`、`tests/test_scanner.py` |
| A1 | 静默时段 + 日上限 + 偏好 API | ✅ | `assistant_policy.py`、`api/assistant.py`、`tests/test_policy.py` |
| A1 | 早报/日报模板 | 不纳入 | 按 2026-12-16 口径不需要，直接在定时任务中配置；`/v1/assistant/brief` 保留不再扩展 |
| A1 | 通知渠道可插拔（Web / hzb_qoder / 插件 IM） | ✅ | `services/notification_channels.py`、`api/assistant.py`（notifications/preferences/brief）、`device/gateway.py` notify、`device_gateway/app.py` `/internal/notify`、`tests/test_notification_channels.py`、`tests/test_notify_gateway.py`、`tests/test_assistant_channels_api.py`；hzb_qoder `connector/client.ts` notify_ack、`service.ts` `receiveNotifications`、`CloudConnectorPanel.tsx` 开关、`notify.test.ts` | Web 内置通知中心（已读/未读/未读数/重试）；hzb_qoder 默认关闭，打开后经 Gateway 推送并写本地 `/api/notifications`；插件渠道（`plugin:feishu` 及通用 webhook）按凭据启用；按渠道投递记录/重试/部分失败隔离 |
| A2 | 邮箱接入 + 日历/GitHub + 跟进/Watch | 🟡 | `services/connections.py`、`services/email_source.py`、`api/assistant.py`（connections CRUD/enable/disable/sync）、`0005`→`0015_assistant_channels_connections.py`、`tests/test_connections.py` | 连接能力框架完成；邮箱 IMAP/OAuth 增量同步入箱已实现；日历/GitHub 仅连接管理（同步 provider 预留）；跟进/Watch 仍未做 |
| A3 | 事件触发建任务 + 本地事件 + L3 | ✅ | 设备 `event` 入箱；L1/L2 门禁；L3 自动草稿发送；关键词相似跨源关联（`/commitments/{id}/related`） |
| A4 | 防打扰评估 + 反馈闭环 | ✅ | `services/assistant_feedback.py`、`api/assistant.py`（feedback/summary/evaluation/apply）、`tests/test_feedback.py` | 防打扰策略（静默/日上限/去重）已有；反馈关联目标并汇总评估、应用建议到偏好 + 审计 |

## P0 缺口补齐（2026-12-15）

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| P0-1 | 步骤/工具/产物投影写入 | ✅ | `services/projections.py`；`activities/core.py`（llm/tool/plan/evaluate/aggregate）、`activities/device.py` 写 `execution_steps`/`tool_invocations`/`artifacts`；`tests/test_projections.py` |
| P0-2 | 真实 Planner / Evaluator / 失败策略 | ✅ | `services/planner.py`（LLM 计划 + DAG 校验 + fallback）、`llm.call_plan`、`services/evaluator.py`、`onFailure` 支持 `fail_fast/continue/retry/needs_approval`；`tests/test_planner.py`、`test_evaluator.py` |
| P0-3 | Reconciler / Recovery / NEEDS_ATTENTION | ✅ | `services/reconciler.py`、`reconciler/main.py`（Temporal describe → 修正投影）、compose `reconciler` 服务；评估缺口/任务待审批进入 `NEEDS_ATTENTION` 并等待 resume；`tests/test_reconciler.py` |
| P0-4 | Policy Engine / 风险审批 | ✅ | `services/policy.py`（allowlist/风险分级/读写）、`core.check_tool_policy`（按注册工具 `risk_level` 解析）、工作流工具调用前门禁；`tests/test_tool_policy.py` |

## P1 一致性与安全补齐（2026-12-15）

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| P1-5 | MCP 发现/连接池/健康/stdio/指纹 | ✅ | `services/mcp_registry.py`、`services/mcp_client.py`、`POST /mcp-servers/{id}/discover`、`GET .../health`；执行时按注册工具路由到对应 Server；指纹漂移与风险映射；stdio 需 `MCP_ALLOW_STDIO` |
| P1-6 | 租户并发配额 + API 限流 | ✅ | `max_active_executions_per_tenant`、`max_parallel_tasks_per_execution`、`security/rate_limit.py` 中间件；超限 429 |
| P1-7 | 调度时区 + 补跑 | ✅ | `scheduler.next_run(..., timezone)`、`POST /schedules/{id}/backfill`、occurrence 去重 |
| P1-8 | PENDING 取消联动 dispatch | ✅ | `dispatches.mark_cancelled_for_execution`、cancel 对 PENDING/QUEUED 直接置 CANCELLED |
| P1-9 | `/input` 幂等 + 审批过期 | ✅ | `execution_input.find_input/record_input`、`Approval.expires_at` 默认 7 天，过期置 `EXPIRED` |
| P1-10 | 设备 epoch / per-task Profile+预算 | ✅ | dispatch 携带 `host_epoch`；Gateway 校验 device/epoch；TaskWorkflow 使用 `task_def.agentProfile` 与 profile `budget_json` |
| P1-11 | OpenTelemetry 埋点入口 | 🟡 | `observability/tracing.py`、`observability/setup.py`、`requirements-observability.txt`；设置 `OTEL_ENABLED=true` 并安装可选依赖后生效，未接真实 collector |

## P2 能力扩展补齐（2026-12-15）

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| P2-12 | Artifact 上传 + file/message step | ✅ | `POST /executions/{id}/artifacts`、`artifacts.upload_bytes`、`projections` 写 `file`/`message` step |
| P2-13 | hzb_qoder TS Connector + 本地 UI | 🟡 | hzb_qoder 已落地 `apps/mastra-server/src/connector/*`、`CloudConnectorPanel.tsx`、`docs/cloud-connector.md`；工具/路径/symlink/配置单测与 tsc/前端构建通过；真实双端 e2e 未跑 |
| P2-14 | 真实栈 E2E/DR/压测/灰度 | ⛔ | Docker 镜像源与 Temporal test-server 下载仍阻塞 |

## Runtime 断联续跑补齐（P0–P2，2026-12-16）

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| R-1 | 输入/审批一致性 | ✅ | `services/execution_input.py`（原子校验执行终态/审批归属/幂等哈希）、`repositories/approvals.py` 单提交、`api/executions.py` `/input` 错误映射与 retry 保留设备绑定；`tests/test_p1_consistency.py` |
| R-2 | 设备网关离线续跑 | ✅ | `device/gateway.py` 断线保留在途、重连去重/补发/过期清理、幂等键确定性请求与终态缓存；`device_gateway/app.py` 504 超时；`tests/test_device_gateway.py` |
| R-3 | 工作流状态/结果与未知结果 | ✅ | `runtime/workflows/root.py` state 查询/等待标记/DAG tasks/`RESULT_UNKNOWN` 中止；`runtime/workflows/task.py` 失败收敛；`runtime/activities/core.py` step 缓存 |
| R-4 | Reconciler 与恢复 | ✅ | `services/reconciler.py` 查询工作流 state/result 修正执行与任务、暂停/取消同步、未收敛集合扩展；`dispatcher/main.py` 回收卡住 submitting；`worker/main.py` 启动标记 RECOVERING；`tests/test_reconciler.py` |
| R-5 | 交接包与回滚 | ✅ | `services/handoff.py` 完整任务包（依赖/策略/证据/引用/审批）、sha256 校验、epoch 栅栏、rollback、幂等导入；`api/handoff.py` 暂停/恢复信号与 rollback；`tests/test_handoff.py` |
| R-6 | 调度补跑 | ✅ | `services/scheduler.py` 有界补跑、occurrence 游标与 next_run 收敛；`tests/test_scheduler.py` |
| R-7 | Outbox 重试/死信与事件保留 | ✅ | `services/outbox.py`、`relay/main.py`；`models.Execution.events_pruned_seq`、`0016_event_retention.py`；`api/executions.py` 过期事件 410；`tests/test_outbox_retention.py`、`test_p1_consistency.py` |
| R-8 | 工具调用/上下文/记忆/预算/评估 | ✅ | `services/tool_catalog.py` 动态目录与 allowlist 别名；`runtime/activities/llm.py`原生 tools/tool_calls 与模型聚合；`agent_context.py` 上下文快照；`core.py` 预算前置校验/memory 提取；`services/memory.py` 限额；`services/evaluator.py` 模型评估+确定性回退；`tests/test_agent_runtime_tools.py`、`test_llm_http.py` |

## 横切与阻塞

| 项 | 状态 | 说明 |
|---|---|---|
| 单元/仓储测试 | ✅ | 200 passed + 1 skipped，SQLite |
| ASGI 集成测试 | ✅ | `tests/test_api_integration.py`（执行/助理/Skill/调度/Profile/Workspace/MCP/Webhook 输入） |
| 真实分支测试 | ✅ | `test_llm_http`、`test_mcp_http`（fake AsyncClient）、`test_artifacts`（对象存储降级） |
| Activity 层测试 | ✅ | `tests/test_activities.py`（状态/事件 seq/计划/任务状态/上下文装配） |
| 本地 Workflow E2E（opt-in） | 🟡 | `tests/test_workflow_e2e.py`（`RUN_WORKFLOW_E2E=1`） | 需下载 Temporal test-server 二进制，当前网络阻塞；默认跳过 |
| 契约 API 补齐 | ✅ | `agent-profiles`(CRUD/PATCH)、`workspaces`(列表/详情)、`mcp-servers`(列表/详情)/`tools`/`tools/{name}/invoke`、设备列表/详情/工具/调用记录、执行列表(cursor 分页)/tasks/artifacts/events(SSE + after_seq)/审批/retry、artifact 下载/预览、webhook 执行输入、调度 runs/pause/resume/trigger/PATCH |
| 确定性静态门禁 | ✅ | `backend/scripts/check_determinism.py`、`make check-determinism`、`tests/test_determinism.py` |
| 真实栈验收 | ⛔ | Docker Hub 镜像全部 MISSING，需 mirror/VPN/私有源 |
| 真实 LLM/MCP 凭据验证 | ⬜ | `backend/.env` 配置后重启服务 |
| Redis SSE 集成测试 | ⬜ | 需真实 Redis |
| 契约 codegen 自动化 | ✅ | `contracts/codegen/generate.py`、`make codegen`、`tests/test_codegen.py`（漂移校验） |
| 可观测看板 | ⬜ | 仅基础字段/日志 |
| 安全审查 | ⬜ | |

## 能力对齐方案（仅方案，未开发）

| 项 | 状态 | 说明 |
|---|---|---|
| MCP / Skill / Plugin 跨端对齐方案 | ✅ 方案 | `docs/capability-alignment.md`：统一能力模型、执行面打通、资产同步 v1.1、插件策略、安全补齐、P0–P3 分期与验收；尚未进入开发 |
| Agent SDK 技术选型与协议设计 | ✅ 方案 | `docs/rfc/19-agent-sdk.md`：首版 TS + Python 薄封装 + 语言无关协议（JSONL over stdio / HTTP+SSE），含架构、消息类型、权限/Hooks、恢复、P0–P2 分期与测试点；尚未进入开发 |

## 下一步（按优先级）

0. 确认 `docs/capability-alignment.md` 中的待确认决策后，从 P0 契约对齐开始开发。
0.1 助手剩余项：日历/GitHub 同步 provider、跟进/Watch（A2 余项）；真实 IMAP 邮箱与真实设备联调。
1. **解除镜像源阻塞**（Docker Desktop mirror / VPN / 私有 registry）→ 跑 `make up && make migrate` + `recovery_smoke.sh`。
2. 配真实 `LLM_*` / `MCP_ENDPOINT` 跑一次端到端。
3. 真实栈 e2e、灰度执行、DR 演练（脚本已就绪）。
4. hzb_qoder TS Connector 落地（本地仓，TS 类型已生成）。

## 维护规则

- 完成任务后：状态改为 ✅/🟡，补证据链接，更新顶部"最后更新"。
- 新增任务：追加到对应期表格，不删除历史行。
- 阻塞项：状态 ⛔，并在"横切与阻塞"写清原因与解除条件。
