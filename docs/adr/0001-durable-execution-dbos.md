# ADR-0001: 使用 DBOS 作为持久化执行内核

## Status

Superseded by [ADR-0007](0007-temporal-mysql-kernel.md)（数据库约束改为 MySQL，DBOS 不支持 MySQL，内核改为 Temporal）。以下内容保留为历史决策记录。

## Context

平台必须支持天级执行、步骤级断点续跑、服务停止后恢复、定时无人值守和多 Agent 并发。旧项目将执行保存在进程内存中，SSE 断开即取消，resume 只重置任务，无法满足要求。

候选方案：

- Temporal
- DBOS Transact
- LangGraph + Postgres checkpointer
- Celery/APScheduler + 自定义状态机

## Decision

使用 DBOS Transact 作为 durable workflow runtime，PostgreSQL 作为 system database。

- 业务执行建模为 workflow。
- LLM、MCP、文件、消息等副作用建模为 step。
- Workflow 只做确定性编排。
- 使用 durable sleep、message/event、queue 和 schedule。
- 通过稳定 workflow ID 和业务幂等键避免重复执行。
- 保留未来迁移 Temporal 的接口边界，但首期不双运行时。

## Consequences

### Positive

- 单区域部署简单，不需要独立 Temporal Server 集群。
- 与 PostgreSQL 运维和事务模型统一。
- 从最后完成 step 恢复，符合硬性需求。
- 支持持久化等待、调度、队列和取消/恢复。
- Python 技术栈与现有 LLM/MCP 代码匹配。

### Negative

- 外部副作用仍需应用幂等，不是开箱即用 exactly-once。
- Workflow 代码必须遵守确定性规则。
- 长运行工作流升级需要版本管理。
- 生态和复杂工作流调试能力弱于 Temporal。
- 全球多区域不是其优势场景。

### Neutral

- 团队需要学习 workflow/step 边界。
- app schema 与 DBOS system schema 需要一起备份。

## Alternatives Considered

### Temporal

优点：成熟的事件历史、活动、信号、调度和多区域能力。

未采用原因：单区域自托管首期引入 Server、可见性存储和额外运维成本；当前规模不需要其完整能力。若未来需要跨区域或更复杂工作流治理，可重新评估。

### LangGraph + PostgresSaver

优点：与 LangChain 生态结合紧密，适合 Agent 图。

未采用原因：checkpoint 主要位于 superstep/node 边界，不等同于任意 LLM/MCP step 的持久化执行；调度、队列、取消和外部幂等仍需自建。

### Celery/APScheduler

优点：任务队列和定时任务简单。

未采用原因：无法自然表达“任意步骤崩溃后从历史继续”，容易退化为任务级重跑。

## References

- https://docs.dbos.dev/python/tutorials/workflow-tutorial
- https://docs.dbos.dev/python/tutorials/step-tutorial
- https://docs.temporal.io/develop/python/core-application
- https://docs.langchain.com/oss/python/langgraph/persistence
