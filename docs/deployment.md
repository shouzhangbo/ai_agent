# 部署与运维

## 1. 部署形态

首期在单台或少量 Linux 主机上使用 Docker Compose：

```text
agent-api
agent-dispatcher
agent-worker
agent-scheduler
agent-mcp-gateway
agent-event-relay
postgres
redis
minio
otel-collector
reverse-proxy
```

API、Worker、Scheduler 必须是可以独立重启的进程。MCP Gateway 和 Event Relay 首期可以独立容器，后续按负载拆分。

## 2. 服务职责

| 服务 | 副本 | 有状态 | 说明 |
|---|---:|---|---|
| agent-api | 2 | 否 | REST/SSE，无状态 |
| agent-dispatcher | 1–N | 否 | workflow dispatch 补投、pause controller、reconciler |
| agent-worker | 1（多副本需 Conductor） | 否 | DBOS executor，兼 Scheduler 角色；进程内并发扩吞吐 |
| agent-scheduler | 首期并入 agent-worker | 否 | 进程内调度角色（ADR-0007）；接入 Conductor 后再独立 |
| agent-mcp-gateway | 1–N | 否 | 连接池可重建 |
| agent-event-relay | 1–N | 否 | outbox SKIP LOCKED |
| postgres | 1 + standby | 是 | 业务与 DBOS system DB |
| redis | 1 + replica | 缓存 | 可重建 |
| minio | 1–N | 是 | 对象存储 |

Scheduler 的 leader 选举可复用 DBOS 队列和唯一调度 ID，不自行实现分布式锁。

> **拓扑约束**（见 [ADR-0007](adr/0007-dbos-topology-and-conductor.md)）：DBOS 官方要求多进程部署接入 Conductor 才能保证工作流恢复正确，自托管 Conductor 免费许可每个应用仅允许 1 个 executor。因此首期把 `agent-worker` 与 `agent-scheduler` 合设在同一个 executor 进程内（Scheduler 为进程内角色），`agent-api`、`agent-dispatcher` 使用 `DBOSClient` 控制接口，不构成 executor。需要 Worker 多副本时，必须先把 Conductor 接入作为前置条件。

## 3. Docker Compose 关键配置

### 3.1 环境变量

- `DATABASE_URL`
- `REDIS_URL`
- `OBJECT_STORE_ENDPOINT/ACCESS_KEY/SECRET_KEY`
- `OIDC_ISSUER/AUDIENCE`
- `LLM_BASE_URL/API_KEY`
- `MCP_CONFIG_PATH`
- `WORK_ROOT`
- `OTEL_EXPORTER_OTLP_ENDPOINT`

真实值通过 secret 注入，不写入 Compose 文件。

### 3.2 卷

- `postgres_data`
- `redis_data`（可选）
- `object_store_data`
- `workspace_data`（仅受控工具容器）
- `otel_data`

宿主目录挂载必须最小化，Worker 不直接挂载对象存储密钥到工具沙箱。

### 3.3 网络

- `edge`：reverse proxy 与 API。
- `internal`：API、Worker、Postgres、Redis、MinIO、OTel。
- `tool-egress`：MCP Gateway 和工具沙箱的出网。
- Postgres 和 Redis 不对公网暴露。

## 4. 启动顺序

1. Postgres 健康。
2. 执行 Alembic app migration。
3. 启动 Redis、MinIO、OTel。
4. 启动 Dispatcher，补投未完成 workflow dispatch 并清理过期 claim。
5. 启动 Worker，DBOS 恢复未完成工作流。
6. 启动 Scheduler 并同步调度。
7. 启动 MCP Gateway。
8. 启动 Event Relay。
9. 启动 API。
10. reverse proxy 切换流量。

就绪检查必须确认数据库和 DBOS 可用，而不只是端口开放。

## 5. 容量规划

初始建议：

- API：2 vCPU / 2GB × 2。
- Worker：4 vCPU / 8GB × 1–2。
- Postgres：4 vCPU / 16GB，SSD。
- Redis：2GB。
- 对象存储：按产物增长配置。

Worker 内存主要消耗在上下文、工具输出和 MCP 连接。必须先限制单次输出和并发，再增加副本。

队列初始并发见 [持久化运行内核](durable-runtime.md#8-并发与队列)。

## 6. 备份与恢复

### 6.1 Postgres

- 每日全量备份。
- 持续 WAL 归档。
- 备份加密并异地保存。
- 每季度做一次完整恢复演练。
- app schema 与 DBOS system schema 必须同一时间点恢复。

### 6.2 对象存储

- 开启版本化。
- 每日元数据备份。
- 大文件使用 multipart 和校验和。

### 6.3 Redis

不作为备份对象。清空后：

1. Event Relay 从 outbox 继续发布。
2. SSE 新连接从 Postgres 重放。
3. 热缓存自动重建。

## 7. 滚动升级

### 7.1 版本隔离：版本化队列 + 版本化 Worker 池

DBOS 的 application name 唯一标识它在 system DB 中的应用数据，无法用"两个 app name"跑两个版本。同一 app 下用版本化队列隔离：

- 队列名带版本后缀：`agent-root-v{ver}`、`agent-task-v{ver}`、`tool-heavy-v{ver}`。
- Worker 启动时只注册自身 `application_version` 对应的队列，且只恢复这些队列里的工作流。
- Submission Dispatcher 按 `execution.workflow_version` 写入对应队列，旧执行只会落回旧队列。
- DBOS 配置中的 `application_version` 与队列后缀保持一致。

### 7.2 升级步骤

1. 备份数据库。
2. 执行向后兼容的 app migration。
3. 部署新 API。
4. 部署新版本 Worker（新 `application_version`，注册 `*-v{N+1}` 队列），旧版本 Worker 保持在线。
5. 观察新版本恢复与错误率。
6. 部署 Scheduler、MCP Gateway、Relay。
7. 新执行按新 `workflow_version` 投递到新队列。
8. 旧队列 `PENDING`/`RUNNING` 归零后，摘除旧版本 Worker 的队列注册并下线。
9. 旧版本执行全部终态后，才能从代码库移除旧版本 workflow 代码。

排空是下线旧版本的硬性前置条件（[M0 spike](../spike/m0_dbos/RESULTS.md) 验证）：新版本 Worker 不消费也不恢复旧版本队列里的执行。若旧版本 Worker 在排空前崩溃，旧执行会停在 `PENDING` 且不会被新版本接管，必须用旧版本镜像重新拉起完成恢复。因此旧版本镜像要保留到旧队列归零，并对"队列存在未完成执行但无对应版本 executor 在线"配置告警。

不能原地修改已开始工作流的 step 语义。破坏性变更必须等待旧版本排空，或提供显式 fork/迁移工具。

### 7.3 多副本前置条件

见 [ADR-0007](adr/0007-dbos-topology-and-conductor.md)。首期 Worker 为单 executor（进程内并发提吞吐）；要运行 Worker 多副本，须先接入 Conductor（SaaS 或自托管付费许可），否则会出现多个 executor 竞争恢复同一工作流。

## 8. 停止与恢复

### 停止 Worker

```text
docker compose stop agent-worker
```

执行状态和 step 历史保留。重新启动：

```text
docker compose start agent-worker
```

DBOS 自动恢复，不需要人工重跑。

### 停止整套服务

先停止 API 和 Scheduler，再停止 Worker，最后停止数据服务。恢复时按启动顺序执行。

### 暂停某个执行

通过 API pause，不使用 `docker stop` 代替业务暂停。

## 9. 监控与维护

- 每日检查备份、磁盘、outbox lag 和失败队列。
- 每周检查 MCP server 健康和工具 schema 变化。
- 每月检查 token/成本和存储配额。
- 每季度演练区域/主机故障恢复。
- 定期更新基础镜像和依赖，升级前跑崩溃恢复测试。

## 10. 扩缩容

- API 和 Relay 可优先水平扩展。
- Worker 扩容以接入 Conductor 为前提（[ADR-0007](adr/0007-dbos-topology-and-conductor.md)）；首期先在单 executor 内调整 `worker_concurrency` 与队列划分。
- MCP Gateway 根据连接池和 server 并发扩展。
- Postgres 优先垂直扩展和读优化；不要过早分库。
- 当单区域自托管达到瓶颈时，再评估托管 Postgres、Kubernetes 或 Temporal 迁移。

## 11. 灾难恢复

单区域故障时从备份恢复 Postgres 和对象存储，重新部署 Worker。由于 DBOS 历史和应用数据一起恢复，可从最后持久化步骤继续。

跨区域高可用不在首期范围。
