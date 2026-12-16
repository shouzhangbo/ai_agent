# 无 Docker 本地开发与测试指南

本文说明如何在本机不使用 Docker 启动项目、接入真实 LLM、运行自动化测试并验证执行链路。

最小本地方案：

- Python venv
- SQLite 作为业务数据库
- 本机 Temporal dev server（`temporal server start-dev`）
- 不安装 Redis、MinIO、MySQL 也能先跑通核心链路

> 只启动 API 可以调健康检查、配置管理、助理等接口；要执行 Agent 任务，需要同时运行 Temporal、Worker 和 Dispatcher。

## 1. 准备 Python 环境

在项目根目录执行：

```bash
cd backend

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

项目文档基线为 Python 3.12；当前环境 Python 3.13 已实际通过测试。

## 2. 安装并启动 Temporal（不用 Docker）

macOS 可用 Homebrew 安装 Temporal CLI：

```bash
brew install temporal
```

启动本地 dev server：

```bash
cd backend
temporal server start-dev --db-filename ./temporal.db
```

默认地址：

- Temporal：`127.0.0.1:7233`
- Temporal UI：`http://localhost:8233`

该进程需要保持运行。`--db-filename` 会把 Temporal 的本地状态保存到文件；不指定时使用内存存储。

## 3. 配置本地 `.env`

项目通过 `pydantic-settings` 读取**当前工作目录下的 `.env`**。从 `backend/` 启动时读取 `backend/.env`。当前仓库里的 `backend/.env` 默认是 Docker 地址，需要改成本地配置：

```dotenv
APP_ENV=dev
AUTH_MODE=dev

DATABASE_URL=sqlite:///./local.db

TEMPORAL_ADDRESS=127.0.0.1:7233
TEMPORAL_NAMESPACE=default
TEMPORAL_TASK_QUEUE=agent-root

# 不使用 MinIO 时留空，Artifact 上传下载不可用但核心执行可运行
OBJECT_STORE_ENDPOINT=

DEVICE_GATEWAY_URL=http://127.0.0.1:8100
INTERNAL_TOKEN=dev-internal

# 不装 Redis 可保留默认值；SSE 会回退到数据库轮询
REDIS_URL=redis://127.0.0.1:6379/0

LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-你的key
LLM_MODEL=gpt-4o-mini

MCP_ENDPOINT=
```

注意：

- `backend/.env` 已被 `.gitignore` 忽略，不要把真实 API Key 提交到仓库。
- 所有后端命令都要在 `backend/` 目录执行，或通过环境变量显式传入配置，否则不会加载 `backend/.env`。
- 本地开发使用 `AUTH_MODE=dev`，Bearer token 格式为 `dev:<tenant_id>:<principal_id>`，例如 `dev:tenant-1:user-1`。

## 4. 初始化 SQLite 数据库

```bash
cd backend
source .venv/bin/activate
alembic upgrade head
```

当前迁移链（0001–0016）已使用临时 SQLite 数据库验证，可正常生成全部表。

SQLite 适合单机本地开发和功能验证。需要更接近生产的行为（并发写入、MySQL 方言、备份恢复）时，再改用本机安装的 MySQL。

## 5. 启动本地进程

分别打开终端，每个终端都进入 `backend/` 并激活 venv。

### 5.1 必启：API

```bash
cd backend
source .venv/bin/activate

uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

启动后可访问：

- 健康检查：`http://127.0.0.1:8000/healthz`
- Swagger：`http://127.0.0.1:8000/docs`

### 5.2 必启：Worker

```bash
cd backend
source .venv/bin/activate

python -m worker.main
```

### 5.3 必启：Dispatcher

```bash
cd backend
source .venv/bin/activate

python -m dispatcher.main
```

### 5.4 按需启动

```bash
# 恢复对账：把 Temporal 状态和数据库投影对齐
python -m reconciler.main

# 助理定时巡检
python -m scanner.main

# 定时调度
python -m scheduler.main

# 设备网关：仅在需要设备工具/本地 Connector 时启动
uvicorn device_gateway.app:app --host 127.0.0.1 --port 8100
```

如果只调 API、助理和配置接口，不执行 Agent 工作流，可以暂不启动 Worker、Dispatcher 和 Temporal。

## 6. 配置 LLM

配置项定义在 `backend/app/config.py`：

```dotenv
LLM_BASE_URL=https://api.openai.com/v1
LLM_API_KEY=sk-xxx
LLM_MODEL=gpt-4o-mini
```

`LLM_BASE_URL` 和 `LLM_API_KEY` 必须同时非空，否则 `runtime/activities/llm.py` 会使用本地 stub，不会发起真实模型请求。

常见 OpenAI 兼容配置：

| 提供方 | `LLM_BASE_URL` | `LLM_MODEL` 示例 |
|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| DeepSeek | `https://api.deepseek.com/v1` | `deepseek-chat` |
| 通义千问 DashScope | `https://dashscope.aliyuncs.com/compatible-mode/v1` | `qwen-plus` |
| 本地 Ollama | `http://127.0.0.1:11434/v1` | 已拉取的模型，如 `qwen2.5:7b` |

注意事项：

- `LLM_BASE_URL` 不要写到 `/chat/completions`，代码会自动拼接 `/chat/completions`。
- Ollama 的 `LLM_API_KEY` 也需要填非空值（例如 `ollama`），因为代码只判断是否为空。
- 模型需要支持 OpenAI 兼容的 `tools` / function calling，否则会回退为普通文本 JSON 解析。
- 修改 `.env` 后需要重启 Worker；若 API 也涉及模型调用，建议同步重启 API。

## 7. 冒烟验证

确认 API 启动：

```bash
curl -s http://127.0.0.1:8000/healthz
```

预期输出：

```json
{"status":"ok"}
```

创建执行任务：

```bash
curl -s -X POST http://127.0.0.1:8000/v1/executions \
  -H 'Authorization: Bearer dev:tenant-1:user-1' \
  -H 'Idempotency-Key: local-demo-1' \
  -H 'Content-Type: application/json' \
  -d '{"prompt":"用工具查询并总结"}'
```

从返回结果取 `id`，查看执行状态：

```bash
curl -s http://127.0.0.1:8000/v1/executions/<execution_id> \
  -H 'Authorization: Bearer dev:tenant-1:user-1'
```

订阅执行事件：

```bash
curl -N http://127.0.0.1:8000/v1/executions/<execution_id>/events \
  -H 'Authorization: Bearer dev:tenant-1:user-1'
```

执行状态长期停留在 `PENDING` 时，优先检查 Temporal、Worker、Dispatcher 是否启动，以及 `TEMPORAL_ADDRESS` 是否指向 `127.0.0.1:7233`。

## 8. 运行自动化测试

不需要 Docker 即可运行后端测试套件：

```bash
cd backend
source .venv/bin/activate
python -m pytest -q
```

当前基线结果：`228 passed, 1 skipped`。

跳过的 1 项是真实 Temporal 本地 Workflow E2E（`tests/test_workflow_e2e.py`），默认不启用，需要设置 `RUN_WORKFLOW_E2E=1` 并提供可用的 Temporal 测试环境。

## 9. 不装 Docker 时的能力降级

| 组件 | 本地处理方式 |
|---|---|
| MySQL | 使用 SQLite 替代，适合单机开发验证 |
| Temporal | 使用 `temporal server start-dev` 替代 Docker 容器 |
| Redis | 可跳过；不启动 `relay` 时 API SSE 走数据库轮询兜底 |
| MinIO | 将 `OBJECT_STORE_ENDPOINT` 留空关闭；Artifact 上传下载不可用 |
| Skill 脚本沙箱 | 依赖 Docker `--network=none` 沙箱；不启 Docker 时 Skill 管理可用，但真实脚本沙箱执行不可用 |
| 设备网关 | 需要设备工具或本地 Connector 时单独启动 `device_gateway.app` |
| MCP | 可以先不接；配置 MCP Server 后由 Worker 调用真实 MCP。stdio 传输还需显式设置 `MCP_ALLOW_STDIO=1` |

## 10. 常见问题

### `.env` 没生效

确认命令在 `backend/` 目录执行，或者把变量显式导出到进程环境。`SettingsConfigDict(env_file=".env")` 按当前工作目录查找文件。

### LLM 没有真实请求

检查 `LLM_BASE_URL` 和 `LLM_API_KEY` 是否都非空。只配一个仍会走 stub。配置后重启 Worker。

### 执行一直 `PENDING`

检查：

1. `temporal server start-dev` 是否运行在 `127.0.0.1:7233`；
2. `python -m worker.main` 是否启动并连上 Temporal；
3. `python -m dispatcher.main` 是否运行；
4. 数据库是否已执行 `alembic upgrade head`。

### SQLite 数据库并发写报错

SQLite 只建议用于本地开发和低并发测试。需要多进程高频写入时，使用本机 MySQL 并修改 `DATABASE_URL`。
