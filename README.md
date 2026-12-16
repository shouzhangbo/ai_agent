# Durable Agent Platform

面向单区域自托管场景的通用云端 Agent 平台。核心目标是让一次 Agent 执行可以持续数天、跨进程重启恢复、从最后完成的活动继续，并支持定时无人值守运行、DAG 编排、多 Agent 并发和 MCP 原生工具。

## 设计结论

- **执行内核**：Temporal（Python SDK）+ MySQL 8.0。工作流代码只做确定性编排，LLM、MCP、文件、消息等副作用封装为持久化 Activity。
- **部署形态**：模块化单体，API、Worker、Scheduler 分进程部署；Temporal 作为独立自托管集群；首期使用 Docker Compose，不引入 Kubernetes 和微服务拆分。
- **状态真相**：MySQL 8.0 承载业务数据；Temporal 自带持久化库记录工作流历史。Redis Streams 只做实时事件分发和背压加速，丢失后可从 MySQL 重放。
- **工具模型**：MCP Server 是主要工具来源；文件、Shell、浏览器等高风险能力通过受控适配器暴露。
- **多 Agent**：DAG 节点映射为独立子工作流，父工作流负责依赖、并发上限、汇总和取消传播。
- **恢复粒度**：以持久化 Activity 为边界。已完成的 LLM 调用、工具调用、文件写入和子任务不会因服务重启而重跑。
- **外部副作用**：框架保证恢复，应用通过幂等键、去重账本和提供方请求 ID 保证业务侧尽量只执行一次。

## 文档导航

| 文档 | 内容 |
|---|---|
| [整体技术方案](docs/technical-design.md) | 总纲：分层、模块、数据流、接口、演进 |
| [模块 RFC](docs/rfc/README.md) | 18 个模块的可执行 RFC（接口/表/状态机/测试点） |
| [技术开发规划](docs/dev-plan.md) | 4 期工程执行：范围、RFC、里程碑、质量门禁 |
| [开发进度总表](docs/progress.md) | 已完成/进行中/未开始任务与阻塞项 |
| [需求与边界](docs/requirements.md) | 功能需求、非功能需求、验收标准和明确不做的事情 |
| [总体架构](docs/architecture-overview.md) | 组件、部署拓扑、数据流和模块边界 |
| [Harness 层](docs/harness.md) | 执行保障层：Dispatch、生命周期、策略、预算、事件和恢复 |
| [持久化运行内核](docs/durable-runtime.md) | Workflow/Activity、恢复、幂等、调度、停止和继续 |
| [状态机](docs/state-machine.md) | 执行、任务、审批和调度的状态转换 |
| [数据模型](docs/data-model.md) | MySQL 表、索引、约束和保留策略 |
| [API 契约](docs/api-contract.md) | REST、SSE、错误模型和幂等请求 |
| [事件协议](docs/event-protocol.md) | 事件信封、序号、重放、顺序和前端消费 |
| [MCP 工具系统](docs/mcp-tools.md) | 工具发现、连接池、权限、超时和审计 |
| [多 Agent 与 DAG](docs/multi-agent.md) | 子工作流、并发控制、上下文隔离和取消传播 |
| [安全设计](docs/security.md) | 租户隔离、沙箱、密钥、提示注入和审计 |
| [可观测性](docs/observability.md) | 日志、指标、追踪、告警和运行手册 |
| [部署与运维](docs/deployment.md) | Docker Compose、备份、扩缩容和升级 |
| [无 Docker 本地开发](docs/local-dev-no-docker.md) | Python venv + SQLite + 本机 Temporal dev server 与 LLM 配置 |
| [发布与灰度](docs/release.md) | 灰度批次、开关、门禁与回滚 |
| [测试与验收](docs/testing.md) | 崩溃注入、恢复、调度、MCP 和安全测试 |
| [旧项目迁移](docs/migration-from-ai-web-agent.md) | 可复用资产、迁移顺序和不可直接复用部分 |
| [开发规划](docs/roadmap.md) | 4 期路线图、本地/云端分工与里程碑 |
| [MVP 技术文档](docs/mvp.md) | 第 1 期云端 durable Agent 最小闭环 |
| [云+本地对接](docs/local-connector.md) | Local Connector 协议与云本地协同运行逻辑 |
| [运行与数据交换](docs/cloud-local-runtime.md) | 执行归属/交接、上下文与记忆交换 |
| [对接协议契约](docs/protocol.md) | 消息信封、TaskPackage Schema、错误码 |
| [契约源码](contracts/README.md) | JSON Schema、TS 类型、黄金 fixtures |
| [双端联合开发](docs/joint-development.md) | 契约优先开发、版本兼容、运行协调 |
| [个人助理](docs/personal-assistant.md) | 常驻事件驱动助理：插件/MCP、主动提醒与推进 |
| [ADR 索引](docs/adr/README.md) | 关键技术决策及备选方案 |

## 最小运行拓扑

```text
Client / IM / Webhook
        |
   Reverse Proxy
        |
   Control API  ---- MySQL(app schema)
        |                 ^
        |                 |
   Temporal Frontend ---- Temporal Server(MySQL persistence)
        |                 |
        |                 v
     Worker <---- Task Queue / Workflows / Activities
        |
        +---- MCP Gateway ---- MCP Servers
        +---- Object Storage
        +---- LLM Providers

   Event Relay ------- Redis Streams
        ^                 |
        |                 v
     Outbox            SSE Gateway
```

API 只负责鉴权、参数校验、提交执行和查询；任何长时间运行逻辑都不在 API 请求生命周期内。Worker 可以在任意时刻被终止，重启后由 Temporal 根据持久化历史恢复。

## 版本基线

本方案编写时核对的版本基线为 2026-12-08：

- Temporal Python SDK 1.x
- Temporal Server 自托管
- MySQL 8.0
- Redis 7
- Python 3.12
- FastAPI + SQLAlchemy + Alembic

实施时应锁定经过验证的次版本，并在升级前执行兼容性和崩溃恢复测试。

## 使用方式

本文档是架构和技术方案，不包含可直接运行的应用代码。建议先阅读 [需求与边界](docs/requirements.md)、[总体架构](docs/architecture-overview.md) 和 [持久化运行内核](docs/durable-runtime.md)，再按 [实施路线](docs/requirements.md#7-实施路线) 分阶段落地。

选型变更记录见 [ADR-0007](docs/adr/0007-temporal-mysql-kernel.md)（Temporal + MySQL 取代 DBOS + PostgreSQL）。