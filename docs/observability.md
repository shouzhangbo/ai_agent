# 可观测性

## 1. 目标

能够回答：

- 哪个执行卡住了，卡在哪个 step 或工具？
- Worker 重启后哪些步骤被恢复，哪些被重试？
- 为什么某个定时任务没有触发？
- 哪个 MCP Server 延迟或错误率高？
- 事件是否积压，SSE 是否落后？
- 每个租户消耗了多少 token、工具调用和存储？

## 2. Trace 关联

统一字段：

```text
tenant_id
principal_id
execution_id
workflow_id
task_id
logical_step_id
tool_call_id
trace_id
schedule_id
```

API、workflow、step、MCP、LLM 和对象存储调用通过 OpenTelemetry context 串联。

## 3. 日志

结构化 JSON：

```json
{
  "level": "INFO",
  "event": "step.completed",
  "ts": "2026-11-26T10:00:00Z",
  "service": "worker",
  "execution_id": "exec_...",
  "workflow_id": "exec:tenant:execution",
  "logical_step_id": "task_x.tool.call_3",
  "duration_ms": 842,
  "trace_id": "..."
}
```

规则：

- 不记录完整 prompt、工具输出和凭证。
- 错误日志包含稳定 error code 和可诊断上下文。
- 同一 trace 可检索所有关联日志。
- 日志级别可运行时调整。

## 4. 指标

### 4.1 API

- 请求量、P95/P99 延迟、错误率。
- SSE 连接数、重连率、事件延迟。
- 限流拒绝数。
- DBOS 控制调用延迟和失败。

### 4.2 Workflow

- pending/running/waiting/paused/failed 执行数。
- workflow 恢复次数。
- step 成功率、重试次数、耗时。
- 执行时长分布。
- 队列等待时间。
- 子任务并发和失败率。

### 4.3 MCP

- server 健康状态。
- 工具调用量、错误率、P95 延迟。
- 连接池使用率。
- 超时、限流、熔断。
- 高风险工具审批率。

### 4.4 数据与事件

- outbox 未发布数量和最老事件年龄。
- Redis Stream lag。
- Postgres 连接、慢查询、锁等待。
- 对象存储错误和容量。

### 4.5 成本

- LLM token 使用和估算成本。
- MCP 调用成本（如可获取）。
- 存储容量。
- 每租户预算使用率。

## 5. 告警

| 告警 | 建议阈值 |
|---|---|
| Worker 无健康实例 | 持续 1 分钟 |
| outbox 最老事件 > 60 秒 | 5 分钟 |
| DBOS 恢复失败 | 任意发生 |
| 执行失败率突增 | 5 分钟窗口 > 10% |
| MCP 错误率 | 5 分钟 > 20% |
| Postgres 磁盘 | > 75% |
| 备份失败 | 任意发生 |
| 调度错过 | occurrence 延迟 > 2 分钟 |

告警必须包含 execution、workflow、tenant 和 trace 的下钻链接。

## 6. 运行手册

### 6.1 Worker 全部不可用

1. 检查 Worker health 和 DBOS system schema 连接。
2. 检查 Postgres 锁和连接池。
3. 恢复至少一个 Worker。
4. 观察恢复次数和失败队列。
5. 对 RESULT_UNKNOWN 执行人工核查。

### 6.2 事件不实时

1. 检查 Postgres events/outbox 是否继续增长。
2. 检查 Relay 健康和 Redis。
3. Redis 故障时确认 SSE 已退化到 Postgres 轮询。
4. 恢复 Redis 后确认 lag 归零。

### 6.3 定时任务未触发

1. 检查 app schedule 和 DBOS schedule 状态。
2. 检查 Scheduler 健康和时区。
3. 检查 occurrence 是否已被占用。
4. 手动触发并记录审计。

### 6.4 MCP Server 故障

1. 熔断故障 server。
2. 保留其他 server 可用。
3. 使用缓存目录仅供只读规划，不执行旧工具调用。
4. 恢复连接后刷新能力缓存。

## 7. 采集与保留

- OpenTelemetry Collector 接收 trace/metrics/logs。
- 指标保留 30–90 天。
- trace 保留 7–14 天，敏感执行可关闭。
- 应用日志保留 30 天。
- 审计和事件按数据模型中的策略保留。

## 8. 调试接口

仅 operator 可访问：

- 执行 step 列表。
- DBOS workflow history 摘要。
- outbox lag。
- MCP server 健康。
- schedule occurrence。
- 受控的重新投递和恢复操作。

调试接口不能直接修改工作流历史或绕过权限策略。
