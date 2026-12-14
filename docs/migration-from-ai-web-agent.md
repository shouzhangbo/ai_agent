# 从 ai_web_agent 迁移

## 1. 迁移策略

采用**新仓库、新执行内核、选择性复用**，不把旧项目整体包装成 durable workflow。

原因：

- 旧执行状态主要存在进程内 `app.state.graph_tasks`。
- SSE 断开目前会取消执行。
- resume 只重置目标任务，不具备 step 级幂等。
- LLM 和工具直接在 LangGraph node 内执行。
- 内置工具与业务逻辑耦合。

## 2. 可复用资产

前期评估约有 700 行实现和若干契约值得复用，实际迁移前需重新审查依赖和安全边界。

### 2.1 直接复用或小幅改造

| 旧文件 | 新位置建议 | 处理 |
|---|---|---|
| `backend/app/agent/llm_client.py` | `steps/llm_client.py` | 保留 OpenAI 兼容调用、reasoning_content、usage；外包超时和幂等 |
| `backend/app/agent/multimodal_client.py` | `steps/multimodal_client.py` | 保留多模态请求结构 |
| `backend/app/runtime/audit.py` | `observability/audit.py` | 保留脱敏；改为 MySQL 审计写入 |
| `backend/app/tools/file_tool.py` | `tools/builtin/filesystem.py` | 保留 resolve + relative_to；增加符号链接和沙箱限制 |
| `docs/sse-tags.md` | `docs/event-protocol.md` | 复用事件命名，统一 schemaVersion 和 seq |
| `prompt_manager.py` 中 JSON 契约 | `planner/contracts.py` | 提取需求、计划和评估 schema，去除业务硬编码 |
| `workspace_store.py` 产物清单概念 | `artifacts/` | 保留 manifest 思路，改为对象存储 + MySQL 元数据 |

### 2.2 只复用设计思想

- `_tool_catalog()` 从 schema 生成精简目录。
- `tool_router.py` 的风险分类。
- `agent_bridge.py` 的 transport-independent graph 调用思想。
- 现有 plan/task/checkpoint/trace/artifact 目录概念。

这些思想需要放到新的 MCP registry、policy engine 和 durable step 中。

## 3. 不可直接复用

| 旧实现 | 问题 | 新方案 |
|---|---|---|
| `graph.py` / `nodes.py` 直接执行 | 网络和工具副作用位于 workflow | 拆成纯 workflow + step |
| `executor.py` 双循环 | 进程内循环，无法逐步恢复 | 每轮 LLM/tool 独立 step |
| `state_store.py` resume | 任务级重置，已完成任务可能被重跑 | Temporal activity 历史 |
| `api/agent.py` `app.state.graph_tasks` | 任务只在当前进程 | Temporal workflow ID/handle |
| `ConfirmationManager._pending` | asyncio.Future 内存状态 | durable message/event |
| `sse_emitter.py` 内存 Queue | 无跨进程 fan-out | MySQL outbox + Redis |
| `command_runner.py` 直接 shell | 未沙箱 | 沙箱容器适配器 |
| `tool_router.py` 1175 行 if 链 | 工具与内核耦合 | MCP registry + adapter |
| SQLite 业务库 | 不适合多 Worker durable system DB | MySQL 8.0 |

## 4. 状态迁移

首期**不迁移进行中的旧执行**。

可迁移：

- 租户和用户元数据。
- 历史会话摘要。
- 产物文件及 manifest。
- 历史审计摘要。
- MCP server 配置（去除明文凭证）。

不可迁移：

- `app.state.graph_tasks`。
- 内存 Future。
- 旧 checkpoint 中的 `toolCallHistory` 占位字段。
- 进行中的 LangGraph 状态。

迁移后旧 execution ID 与新 execution ID 建立 `source_execution_id` 引用，仅用于追溯。

## 5. 推荐迁移顺序

1. 建立新仓库和文档。
2. 实现 MySQL schema、Temporal runtime 和事件。
3. 移植 LLM client 为 step。
4. 移植文件安全和审计。
5. 实现 MCP registry 和少量内置工具。
6. 实现 Root/Task workflow。
7. 实现 SSE 和基础前端。
8. 增加调度、多 Agent 和安全沙箱。
9. 导入历史元数据和产物。
10. 旧系统只读保留，最终下线。

## 6. 前端影响

旧前端存在接口不一致，例如调用不存在的 `/sessions/{id}/generate-stream`，事件名也与后端 23-event 协议不一致。新前端应直接基于：

- `POST /v1/executions`
- `GET /v1/executions/{id}`
- `GET /v1/executions/{id}/events`
- `POST /v1/executions/{id}/input`

可以先保留现有 UI 视觉和组件，但重写数据层和事件 reducer。

## 7. 契约兼容

新系统不承诺与旧 SSE 字段完全兼容。可以提供短期适配层：

- 旧 event name → 新 event name 映射。
- 旧 session ID → 新 execution ID 映射。
- 旧 artifact manifest → 新 artifact metadata。

适配层只用于迁移期，不进入新内核。

## 8. 回滚

- 新系统上线初期保持旧系统只读。
- 所有新写入发生在新数据库。
- 若需要回滚，切换流量到旧系统，但旧系统不能恢复新 durable 工作流。
- 因此回滚窗口内新执行应限制在可接受范围。
- 数据库和对象存储备份在切换点完整保留。

## 9. 完成标准

- 新系统通过 [测试与验收](testing.md)。
- 核心用户路径不依赖旧代码。
- 旧进行中执行已自然完成或人工终止。
- 历史产物可查询和下载。
- 旧系统停写并保留只读备份。
