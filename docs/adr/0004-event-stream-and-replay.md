# ADR-0004: 事件使用 Postgres outbox + Redis Streams

## Status

Accepted

## Context

事件需要持久化、执行内有序、支持 SSE 重放和跨 API/Worker 实时分发。旧项目使用内存 Queue，服务重启或跨进程时会丢失实时订阅。

## Decision

- PostgreSQL `events` 是事件事实来源。
- 写事件与 outbox 在同一事务提交。
- Relay 将 outbox 发布到 Redis Streams。
- SSE 网关先重放 Postgres，再消费 Redis，并用 Postgres seq 校正。
- Redis 可清空，功能退化为 Postgres 轮询。

## Consequences

### Positive

- 重启后事件不丢失。
- 状态与事件一致。
- 多 API 实例可共享实时流。
- Redis 故障不阻塞工作流。

### Negative

- 多一个 relay 组件。
- 需要处理重放与订阅切换窗口。
- Redis 重复发布需要客户端去重。
- 事件量大时需要保留和分区策略。

### Neutral

- DBOS workflow stream 可用于补充，但不作为唯一业务事件来源。

## Alternatives Considered

### 仅 DBOS stream

持久化能力强，但业务保留、权限查询和多 API 消费仍需额外层；step 级写入为 at-least-once。

### 仅 Redis Streams

实时性好，但 Redis 不是本方案的事实存储，丢失后无法完整重放。

### Kafka

适合超大规模和长期事件流，但首期自托管运维成本过高。

## References

- https://docs.dbos.dev/python/tutorials/workflow-communication
