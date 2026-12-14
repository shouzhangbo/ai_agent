# ADR-0007: 持久化内核改为 Temporal + MySQL，取代 DBOS + PostgreSQL

## Status

Accepted（Supersedes [ADR-0001](0001-durable-execution-dbos.md) 与 [ADR-0002](0002-postgres-system-database.md)）

## Context

部署约束要求数据库使用 MySQL。而 DBOS Transact 的系统库只支持 PostgreSQL 及其兼容库，不支持 MySQL——无法把 DBOS 原样迁到 MySQL。

因此"数据库改 MySQL"实际等价于"替换持久化执行内核"。需要在 MySQL 上重新选择 durable workflow runtime。

候选：

- **Temporal**：业界最成熟的 durable workflow 引擎，官方支持 MySQL 持久化后端；workflow / activity / timer / signal / schedule / cancellation / versioning 语义完整。
- **自研 outbox 引擎**：在 MySQL 上手写状态机 + Worker 轮询。部署最轻，但等于从零实现持久化执行，风险与工作量极高。
- **Conductor / 其他**：生态与 Python 支持弱于 Temporal。

## Decision

- 持久化执行内核改用 **Temporal（Python SDK）**，单区域自托管。
- Temporal 的持久化后端使用 **MySQL 8.0**（独立的 `temporal` 与 `temporal_visibility` 逻辑库）。
- 业务数据库同样使用 **MySQL 8.0**（`agent_platform` 逻辑库），由 Alembic 管理。
- 业务库与 Temporal 库可共用一个 MySQL 集群，但使用不同逻辑库和不同数据库角色，限制交叉访问。
- Redis、对象存储、控制面/运行面拆分方式不变。

### DBOS → Temporal 映射

| 原概念 | 新概念 |
|---|---|
| DBOS Workflow | Temporal Workflow |
| DBOS Step | Temporal Activity（带超时、重试策略、心跳） |
| DBOS system schema | Temporal 持久化库（由 Temporal 自行管理，不用 Alembic 改） |
| `DBOS.sleep()` | `workflow.sleep()` 持久化定时器 |
| `send` / `recv`、`set_event` | Signal / Query / Update |
| DBOS queue | Task Queue + Worker 并发配置 |
| DBOS schedule | Temporal Schedule |
| `cancel_workflow()` | Workflow cancellation scope |
| `resume_workflow()` | 不适用；暂停改为信号驱动的持久等待（见下） |
| workflow history | Temporal event history |
| `workflow_version` / `application_version` | `workflow.get_version` / patch + Worker Build ID 版本化 |
| 稳定 workflow ID | Temporal Workflow ID |

### 暂停语义重设计

原方案用"业务 PAUSED ↔ DBOS CANCELLED"映射来释放 Worker，是因为 DBOS 需要 cancel 才能让出执行。Temporal 不需要：

- 收到 `pause` signal 后，Root 转发给子工作流，每个工作流在当前 activity 结束后 `await workflow.wait_condition(lambda: self._resumed)`。
- 收到 `resume` signal 后把 `_resumed` 置真，工作流从等待点继续。
- 等待期间不占用 Worker 执行线程，Workflow 历史持久，Worker 可随时停止/重启。
- 因此**删除 PAUSED↔CANCELLED 的有意映射**与 Pause Controller 的 cancel 步骤，暂停状态就是"工作流在等 resume signal"。

### PostgreSQL → MySQL 类型/能力映射

| PostgreSQL | MySQL 8.0 |
|---|---|
| `jsonb` | `json`（需要索引时用生成列 + 普通索引，或 JSON 数组多值索引） |
| `text[]`（如 `principals.roles`） | 独立 `principal_roles` 关联表（可查询）或 `json` 数组 |
| `timestamptz` | `datetime(6)`，统一存 UTC，连接时 `time_zone='+00:00'` |
| `bigint GENERATED ALWAYS AS IDENTITY` | `bigint AUTO_INCREMENT` |
| `uuid` PK | `char(36)`，或 `binary(16)` + `UUID_TO_BIN(uuid,1)` 提升索引局部性 |
| `FOR UPDATE SKIP LOCKED` | 支持（8.0+） |
| **RLS / `SET LOCAL app.tenant_id`** | **不支持**；改为应用层强制租户谓词 + 复合键 + 静态检查（见 Consequence） |
| `CREATE SCHEMA` | 逻辑库（MySQL 的 schema = database） |

## Consequences

### Positive

- 满足"使用 MySQL"的部署约束。
- Temporal 的 workflow 历史、版本化、定时器、信号、取消、调度语义成熟，比 DBOS 更完整，降低长流程可靠性的自研负担。
- 暂停改为信号等待，比 DBOS 的 cancel 释放更干净，业务状态与运行时状态不再需要"PAUSED = CANCELLED"的反直觉映射。

### Negative

- 运维多一个 Temporal Server 集群（Frontend/History/Matching/Worker + 可见性库），比 DBOS 单库重。
- Temporal 的确定性约束同样存在，仍需确定性纪律与版本化；但工具（`get_version`/patch/Build ID）比原方案更完备。
- **MySQL 无 RLS**：租户隔离从"数据库纵深防御"降级为"应用层强制 + 复合键 + 静态检查 + 测试覆盖"，安全等级需要重新评估。
- `json` 索引能力弱于 `jsonb`，需要生成列/多值索引补偿。
- 原有 ADR-0001/0002 的"单库、无独立 Server"优势不再成立。

## Alternatives Considered

### 保留 DBOS（需保留 PostgreSQL）

不满足 MySQL 约束，否决。若约束可放宽，原 ADR-0001 仍是更轻的选择。

### 自研 MySQL outbox 引擎

部署最轻，但要自建 workflow 历史、重试、定时器、信号、取消、调度，属于重复造 durable runtime，风险与工期不可接受。

## References

- https://docs.temporal.io/
- https://docs.temporal.io/self-hosted-guide/setup
- https://docs.temporal.io/develop/python/python-sdk-sync-vs-async