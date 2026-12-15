# Architecture Decision Records

本目录记录影响系统边界、可靠性和运维方式的决策。

| ADR | 标题 | 状态 |
|---|---|---|
| [0001](0001-durable-execution-dbos.md) | 使用 DBOS 作为持久化执行内核 | Accepted |
| [0002](0002-postgres-system-database.md) | PostgreSQL 同时承载业务与 DBOS system DB | Accepted |
| [0003](0003-mcp-native-tools.md) | 工具系统采用 MCP-first | Accepted |
| [0004](0004-event-stream-and-replay.md) | 事件使用 Postgres outbox + Redis Streams | Accepted |
| [0005](0005-multi-agent-child-workflows.md) | 多 Agent 使用持久化子工作流和 DAG | Accepted |
| [0006](0006-modular-monolith-single-region.md) | 首期采用单区域模块化单体 | Accepted |
| [0007](0007-dbos-topology-and-conductor.md) | DBOS 部署拓扑、Conductor 取舍与版本化队列 | Accepted（M0 spike 已验证） |
| [0008](0008-capability-four-layers.md) | 能力模型采用 Tool / MCP / Skill / Plugin 四层 | Accepted |

## 状态定义

- Proposed：仍在讨论。
- Accepted：已采用。
- Superseded：被后续 ADR 替代。
- Deprecated：不再推荐，但历史执行可能仍依赖。
