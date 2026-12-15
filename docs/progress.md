# 开发进度总表

> 单一进度事实来源。**每完成一个任务都必须更新本表**（状态、证据、备注、更新时间）。
> 最后更新：2026-12-15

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
| P3 能力层 | ✅ | 完成（Skill 含容器沙箱、上下文/记忆、预算、调度、早报）；真实镜像执行待环境 |
| P4 加固发布 | 🟡 | 代码/脚本完成（安全/审计/评估 runner/指标看板/备份/压测/DR/灰度方案）；真实演练与灰度未执行 |
| 助理 A0/A1 | ✅ | 入箱/路由/承诺/执行/草稿、飞书 Webhook、巡检、提醒、静默、日上限 |
| 助理 A2–A4 | ⬜ | 未开始 |

代码规模：约 10012 行；测试：**132 passed, 1 skipped**（SQLite 单元/仓储 + ASGI 集成 + HTTP 分支 + Activity 层）。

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
| P3-5 | A1 运营完善（早报/日报模板、渠道重试） | ✅ | `services/assistant_brief.py`、`POST /v1/assistant/brief`、`tests/test_assistant_brief.py` | 渠道重试仍待做 |

## P4 加固发布

| # | 任务 | 状态 | 备注 |
|---|---|---|---|
| P4-1 | 安全加固（SSRF/沙箱/IDOR/工具指纹/审计/Webhook 签名） | ✅ | `app/security/`、`services/audit.py`、`api/audit.py`、`services/webhook_security.py`、`0012_audit_logs.py`、`tests/test_security.py`、`tests/test_audit.py`、`tests/test_webhook_security.py` | 审计与 Webhook 签名已接入 |
| P4-2 | 评估集 + 回归门禁 | ✅ | `eval/golden_tasks.json`、`scripts/eval_run.py`、`tests/test_eval_fixtures.py` | runner 就绪；真实栈执行待环境 |
| P4-3 | 可观测看板 | ✅ | `/metrics`（Prometheus）、`ops/prometheus.yml`、`ops/grafana-dashboard.json`、`tests/test_metrics.py` | 看板 JSON 就绪 |
| P4-4 | 备份/DR + 滚动升级 + 压测 | ✅ | `scripts/backup_mysql.sh`、`restore_mysql.sh`、`dr_drill.sh`、`load_test.py` | 脚本就绪；未在真实栈执行 |
| P4-5 | A2 多源（邮件/日历/GitHub） | 🟡 | `api/webhooks.py`（github/email/calendar） | Webhook 入箱完成；真实 OAuth 待做 |
| P4-6 | A3/A4 主动建任务 + 防打扰 + 反馈 | 🟡 | `POST /v1/assistant/feedback` | 反馈接口完成；评估闭环待做 |
| P4-7 | 灰度发布 | 🟡 | `docs/release.md` | 方案就绪；灰度执行待做 |

## 助理轨道

| # | 任务 | 状态 | 证据/备注 |
|---|---|---|---|
| A0 | 助理表 + 事件 schema | ✅ | `event_inbox/assistant_*`、`0002/0004` |
| A1 | 事件入箱 + 路由（承诺/执行/草稿） | ✅ | `assistant.process_inbox`、`tests/test_assistant_routes.py` |
| A1 | 飞书 Webhook + 自动处理 | ✅ | `app/api/webhooks.py`、`tests/test_feishu.py` |
| A1 | 定时巡检 + 提醒推送 | ✅ | `assistant_scanner.py`、`scanner/main.py`、`tests/test_scanner.py` |
| A1 | 静默时段 + 日上限 + 偏好 API | ✅ | `assistant_policy.py`、`api/assistant.py`、`tests/test_policy.py` |
| A1 | 早报/日报模板 | ⬜ | 属 A1 运营完善 |
| A2 | 邮件/日历/GitHub + 跟进/Watch | 🟡 | Webhook 入箱已通；OAuth/跟进待做 |
| A3 | 事件触发建任务 + 本地事件 + L3 | ✅ | 设备 `event` 入箱；L1/L2 门禁；L3 自动草稿发送；关键词相似跨源关联（`/commitments/{id}/related`） |
| A4 | 防打扰评估 + 反馈闭环 | 🟡 | 反馈接口已通；评估闭环待做 |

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

## 横切与阻塞

| 项 | 状态 | 说明 |
|---|---|---|
| 单元/仓储测试 | ✅ | 170 passed + 1 skipped，SQLite |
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

## 下一步（按优先级）

1. **解除镜像源阻塞**（Docker Desktop mirror / VPN / 私有 registry）→ 跑 `make up && make migrate` + `recovery_smoke.sh`。
2. 配真实 `LLM_*` / `MCP_ENDPOINT` 跑一次端到端。
3. 真实栈 e2e、灰度执行、DR 演练（脚本已就绪）。
4. hzb_qoder TS Connector 落地（本地仓，TS 类型已生成）。

## 维护规则

- 完成任务后：状态改为 ✅/🟡，补证据链接，更新顶部"最后更新"。
- 新增任务：追加到对应期表格，不删除历史行。
- 阻塞项：状态 ⛔，并在"横切与阻塞"写清原因与解除条件。
