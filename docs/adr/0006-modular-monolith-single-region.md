# ADR-0006: 首期采用单区域模块化单体

## Status

Accepted

## Context

用户已选择单区域自托管。当前团队需要快速验证 durable Agent 产品，而不是提前建设大型分布式平台。

## Decision

- 使用 Docker Compose 部署。
- API、Worker、Scheduler、MCP Gateway、Relay 分进程，但共享代码仓库。
- 不引入 Kubernetes、服务网格和微服务拆分。
- PostgreSQL、Redis、MinIO、OTel Collector 作为基础组件。
- 通过清晰模块边界保留未来拆分能力。

## Consequences

### Positive

- 部署和调试简单。
- 故障域少，适合小团队。
- 与 DBOS + Postgres 的运维模型匹配。
- 能更快完成恢复、MCP 和多 Agent 核心能力。

### Negative

- 单区域和单主机故障影响大。
- API 与 Worker 共享代码库，发布需要协调版本。
- 超大规模时需要重新拆分。

### Neutral

- 可先增加 Worker 副本，而不是拆服务。
- 托管数据库可以在不自建 Kubernetes 的情况下使用。

## Alternatives Considered

### Kubernetes

提供弹性伸缩和滚动升级，但首期学习和运维成本高，且不能替代 durable workflow 设计。

### 微服务

边界清晰，但会把状态、事件和权限问题扩散到跨服务调用。

### 完全单进程

无法验证跨进程恢复，且 API 重启会影响执行。

## References

- 无外部参考；决策基于当前规模、团队和部署约束。
