# ADR-0002: PostgreSQL 同时承载业务与 DBOS system database

## Status

Superseded by [ADR-0007](0007-temporal-mysql-kernel.md)（改为 Temporal + MySQL，业务库与 Temporal 持久化库均使用 MySQL 8.0）。以下内容保留为历史决策记录。

## Context

平台需要事务、JSONB、关系约束、工作流历史、队列和调度状态。系统部署目标为单区域自托管，希望减少数据库种类和备份复杂度。

## Decision

使用 PostgreSQL 16 同时承载：

- `app` schema：租户、执行、任务、事件、outbox、产物、幂等和审计。
- DBOS system schema：工作流、step、队列、调度、消息和 stream。

使用不同数据库角色限制访问。Redis 不作为事实来源。

## Consequences

### Positive

- 状态变化和 outbox 事件可在同一事务提交。
- 统一备份、监控、权限和恢复流程。
- 减少组件数量和运维成本。
- 关系约束和 JSONB 能覆盖主要业务模型。

### Negative

- 工作流流量和业务查询共享数据库资源。
- DBOS system schema 与 app schema 必须一起恢复。
- 大规模事件写入最终可能需要分区或独立分析存储。

### Neutral

- 需要监控连接池、慢查询和锁。
- 可以使用读副本优化查询，但不能替代主库写路径。

## Alternatives Considered

### 独立 DBOS system database

提供更强资源隔离，但增加备份和运维复杂度。首期不采用，后续可按负载拆分。

### SQLite

适合本地原型，不适合多 Worker、并发队列和云端执行。

### MongoDB

灵活 schema 不是当前主要需求；事务、约束和工作流关系更适合 PostgreSQL。

## References

- https://www.postgresql.org/docs/16/
