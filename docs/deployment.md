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
temporal
temporal-ui
mysql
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
| agent-dispatcher | 1–N | 否 | workflow dispatch 补投、pause 协调、reconciler |
| agent-worker | 1–N | 否 | Temporal Worker，可水平扩展 |
| agent-scheduler | 1（leader） | 否 | Temporal Schedule 协调 |
| temporal | 1 套 | 是（持久化用 MySQL） | Temporal Server + UI |
| agent-mcp-gateway | 1–N | 否 | 连接池可重建 |
| agent-event-relay | 1–N | 否 | outbox SKIP LOCKED |
| mysql | 1 + standby | 是 | 业务库 + Temporal 持久化库 |
| redis | 1 + replica | 缓存 | 可重建 |
| minio | 1–N | 是 | 对象存储 |

Scheduler 的 leader 选举可复用 Temporal Schedule 的唯一 ID 与工作流启动幂等，不自行实现分布式锁。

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

- `mysql_data`
- `redis_data`（可选）
- `object_store_data`
- `workspace_data`（仅受控工具容器）
- `otel_data`

宿主目录挂载必须最小化，Worker 不直接挂载对象存储密钥到工具沙箱。

### 3.3 网络

- `edge`：reverse proxy 与 API。
- `internal`：API、Worker、Dispatcher、MySQL、Temporal、Redis、MinIO、OTel。
- `tool-egress`：MCP Gateway 和工具沙箱的出网。
- MySQL 和 Redis 不对公网暴露。

## 4. 启动顺序

1. MySQL 健康。
2. 执行 Alembic app migration。
3. 启动 Temporal Server、UI、Redis、MinIO、OTel。
4. 启动 Dispatcher，补投未完成 workflow dispatch 并清理过期 claim。
5. 启动 Worker，Temporal 恢复未完成工作流。
6. 启动 Scheduler 并同步调度。
7. 启动 MCP Gateway。
8. 启动 Event Relay。
9. 启动 API。
10. reverse proxy 切换流量。

就绪检查必须确认数据库和 Temporal 可用，而不只是端口开放。

## 5. 容量规划

初始建议：

- API：2 vCPU / 2GB × 2。
- Worker：4 vCPU / 8GB × 1–2。
- MySQL：4 vCPU / 16GB，SSD。
- Temporal：4 vCPU / 8GB × 1（Frontend/History/Matching 合部署），按历史库负载再拆。
- Redis：2GB。
- 对象存储：按产物增长配置。

Worker 内存主要消耗在上下文、工具输出和 MCP 连接。必须先限制单次输出和并发，再增加副本。

队列初始并发见 [持久化运行内核](durable-runtime.md#8-并发与队列)。

## 6. 备份与恢复

### 6.1 MySQL

- 每日全量备份。
- 持续 binlog 增量备份。
- 备份加密并异地保存。
- 每季度做一次完整恢复演练。
- 业务库与 Temporal 持久化库必须同一时间点恢复。

### 6.2 对象存储

- 开启版本化。
- 每日元数据备份。
- 大文件使用 multipart 和校验和。

### 6.3 Redis

不作为备份对象。清空后：

1. Event Relay 从 outbox 继续发布。
2. SSE 新连接从 MySQL 重放。
3. 热缓存自动重建。

## 7. 滚动升级

1. 备份数据库。
2. 执行向后兼容的 app migration。
3. 部署新 API。
4. 部署新 Worker 并设置新的 Worker Build ID，旧 Worker 排空在途工作流；`application_version` 仅作业务标记。
5. 观察恢复和错误率。
6. 部署 Scheduler、MCP Gateway、Relay。
7. 新执行使用新 `workflow_version`。
8. 等待旧执行结束后再移除旧代码。

不能原地修改已开始工作流的 step 语义。破坏性变更必须等待旧版本执行排空，或提供显式 fork/迁移工具。

## 8. 停止与恢复

### 停止 Worker

```text
docker compose stop agent-worker
```

执行状态和 step 历史保留。重新启动：

```text
docker compose start agent-worker
```

Temporal 自动恢复，不需要人工重跑。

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
- Worker 根据 queue lag、运行执行数和资源使用率扩展。
- MCP Gateway 根据连接池和 server 并发扩展。
- MySQL 优先垂直扩展和读优化；不要过早分库。
- 当单区域自托管达到瓶颈时，再评估托管数据库、Kubernetes 或迁移到其他 durable 引擎。

## 11. 灾难恢复

单区域故障时从备份恢复 MySQL 和对象存储，重新部署 Worker。由于 Temporal 历史和应用数据一起恢复，可从最后持久化步骤继续。

跨区域高可用不在首期范围。
