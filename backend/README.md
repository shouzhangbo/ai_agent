# ai-agent-cloud backend (P1 skeleton)

## 快速开始

不使用 Docker 的本地运行方式（Python venv + SQLite + 本机 Temporal + LLM 配置）见 [无 Docker 本地开发与测试指南](../docs/local-dev-no-docker.md)。

### Docker Compose

```bash
cp backend/.env.example backend/.env
make up
make migrate
```

- API: http://localhost:8000
- Temporal UI: http://localhost:8080
- MinIO: http://localhost:9001

## 冒烟

```bash
curl -s localhost:8000/healthz
curl -s -X POST localhost:8000/v1/executions \
  -H 'Authorization: Bearer dev:tenant-1:user-1' \
  -H 'Idempotency-Key: demo-1' \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"用工具查询并总结"}'
curl -N localhost:8000/v1/executions/<id>/events -H 'Authorization: Bearer dev:tenant-1:user-1'

# 助理 A0：入箱 -> 承诺
curl -s -X POST localhost:8000/v1/assistant/events \
  -H 'Authorization: Bearer dev:tenant-1:user-1' -H 'Content-Type: application/json' \
  -d '{"source":"feishu","external_id":"evt-1","type":"message","payload":{"text":"明天交报告","commitment":{"what":"交报告","due_at":"2026-12-15T09:00:00"}}}'
curl -s -X POST localhost:8000/v1/assistant/inbox/<inbox_id>/process \
  -H 'Authorization: Bearer dev:tenant-1:user-1'
curl -s localhost:8000/v1/assistant/commitments -H 'Authorization: Bearer dev:tenant-1:user-1'
curl -s localhost:8000/v1/assistant/actions -H 'Authorization: Bearer dev:tenant-1:user-1'

# 飞书 Webhook：URL 校验 + 事件入箱
curl -s -X POST localhost:8000/v1/webhooks/feishu -H 'Content-Type: application/json' \
  -d '{"type":"url_verification","challenge":"abc"}'
curl -s -X POST localhost:8000/v1/webhooks/feishu -H 'Content-Type: application/json' \
  -d '{"schema":"2.0","header":{"event_type":"im.message.receive_v1","event_id":"evt-1","token":""},"event":{"text":"明天交报告"}}'
```

> 事件类型建议：`payload.commitment` 走承诺、`payload.require_execution` 或 `event_type=task/request` 走执行、`payload.draft|needs_reply` 走草稿。

### 助理 A1：偏好 / 巡检 / 提醒

```bash
# 设置静默时段与日上限
curl -s -X PUT localhost:8000/v1/assistant/preferences \
  -H 'Authorization: Bearer dev:tenant-1:user-1' -H 'Content-Type: application/json' \
  -d '{"autonomy_level":"L1","channels":["im"],"quiet_hours":{"start":"22:00","end":"08:00","timezone":"Asia/Shanghai"},"daily_cap":5}'

# 手动触发巡检（后台还有 assistant-scanner 常驻）
curl -s -X POST localhost:8000/v1/assistant/scan -H 'Authorization: Bearer dev:tenant-1:user-1'
curl -s localhost:8000/v1/assistant/reminders -H 'Authorization: Bearer dev:tenant-1:user-1'
```

- 提醒推送走飞书自定义机器人：配置 `FEISHU_BOT_WEBHOOK`（可选 `FEISHU_BOT_SECRET` 签名）。
- 未配置 webhook 时提醒标记 `skipped`，不会静默丢失。
- 静默时段内或超过日上限时提醒保持 `scheduled` 并记录 `last_error`。

### 设备协同（P2-W8）

启动参考 Connector（需 `websockets`，Docker 镜像已含）：

```bash
# 在容器内或本机（api 需可达）
python -m connector.demo_connector \
  --url "ws://localhost:8100/v1/devices/connect?token=dev:tenant-1:dev-1"
```

调用本地工具（设备在线时）：

```bash
curl -s -X POST localhost:8100/v1/devices/dev-1/tools/echo/call \
  -H 'Authorization: Bearer dev:tenant-1:user-1' -H 'Content-Type: application/json' \
  -d '{"args":{"query":"hello"}}'
```

- 设备令牌格式：`dev:<tenant_id>:<device_id>`。
- 云端把调用记入 `local_invocations`；断线重连时 Connector 按 `resume` 补传结果。
- 当前参考 Connector 只实现 `echo`，真实本地工具由 hzb_qoder 侧接入。

## 说明

- 认证：`AUTH_MODE=dev` 时 Bearer 为 `dev:<tenant>:<principal>`。
- LLM/MCP 默认走确定性 stub；配置 `LLM_BASE_URL/LLM_API_KEY`、`MCP_ENDPOINT` 后接入真实服务。
- 迁移：`0001_initial` 使用 metadata 建表；后续迁移请用 `alembic revision --autogenerate`。
- SSE 当前用 MySQL 轮询；Redis 实时消费待 P1-W4 接入。
