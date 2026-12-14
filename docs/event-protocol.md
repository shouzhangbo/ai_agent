# 事件协议

## 1. 目标

事件协议用于：

- 前端实时展示需求理解、计划、任务、工具和结果。
- 断线重连与历史重放。
- IM、Webhook 和外部系统消费。
- 审计和故障诊断。

MySQL 的 `events` 表是事实来源；Redis Streams 只是实时分发通道。

## 2. 事件信封

```json
{
  "schemaVersion": 1,
  "eventId": "evt_01J...",
  "executionId": "exec_...",
  "seq": 128,
  "type": "tool_call_start",
  "ts": "2026-11-26T10:00:00.123Z",
  "traceId": "4bf92f3577b34da6a3ce929d0e0e4736",
  "taskId": "task_...",
  "stepId": "step_...",
  "payload": {}
}
```

字段规则：

- `eventId`：全局唯一，可使用 UUID/ULID。
- `seq`：从 1 开始，在单个 execution 内严格递增。
- `ts`：事件写入时间，不作为排序依据。
- `payload`：必须可 JSON 序列化，不包含明文密钥。
- `traceId`：贯穿 API、workflow、step 和工具调用。

## 3. SSE 格式

```text
event: phase_update
id: 42
data: {"schemaVersion":1,"eventId":"...","executionId":"...","seq":42,"type":"phase_update",...}

```

约定：

- `event` 使用 snake_case。
- `id` 使用十进制 `seq`，便于 `Last-Event-ID`。
- 心跳使用 `: keepalive` 注释帧，不占 seq。
- 一条事件只出现一次；重连时按 seq 去重。
- 终态事件后关闭连接。

## 4. 事件类型

保留旧项目中有价值的命名，同时增加 durable runtime 所需事件。

| 分类 | 事件 |
|---|---|
| 连接与工作区 | `session`, `workspace_ready`, `attachments` |
| 需求与计划 | `phase_update`, `thinking`, `requirement_understanding`, `plan_start`, `plan_item`, `plan_end` |
| 人工输入 | `need_user_input`, `user_input_received`, `approval_resolved` |
| 任务 | `task_update`, `task_start`, `task_chunk`, `task_end` |
| 工具 | `tool_call_start`, `tool_call_end`, `tool_policy_denied` |
| 产物 | `task_file`, `artifact_ready` |
| 评估与终态 | `evaluation_result`, `agent_done`, `error` |
| 重放与恢复 | `replay`, `replay_done`, `execution_resumed`, `execution_paused`, `execution_cancelled` |
| 调度 | `schedule_triggered`, `schedule_skipped`, `schedule_failed` |
| 多 Agent | `subagent_started`, `subagent_finished`, `subagent_failed` |
| 助理 | `assistant_triggered`, `commitment_detected`, `reminder_due`, `draft_proposed`, `assistant_ignored` |

旧项目 `docs/sse-tags.md` 中已有 23 个事件可作为兼容参考，但新协议统一使用 `schemaVersion`，不复制旧的异构字段。

## 5. 写入与发布

### 5.1 事务写入

`append_event` step 在一个事务中：

1. 锁定 execution 行或递增 `last_event_seq`。
2. 插入 `events`。
3. 插入 `outbox`。
4. 更新 execution 投影状态（如有）。
5. 提交。

如果事务回滚，事件和状态都不生效。Relay 只能看到已提交事件。

### 5.2 Outbox Relay

```text
SELECT outbox JOIN events
WHERE published_at IS NULL
ORDER BY event.id
LIMIT 100
FOR UPDATE SKIP LOCKED
```

发布成功后标记 `published_at`。失败重试并记录 attempts。Redis 不可用时 outbox 自然积压，不阻塞工作流。

### 5.3 SSE 实时消费

SSE 网关启动时：

1. 从 MySQL 按 `after_seq` 重放。
2. 获取当前最大 seq `S`。
3. 从 Redis Stream 消费并过滤 `seq > S`。
4. 周期性用 MySQL 最大 seq 校正。
5. 对重复 seq 去重。

这样即使重放与实时订阅之间有窗口，也不会漏事件。

## 6. 顺序与一致性

- 顺序仅在 execution 内保证。
- 不同 execution 的事件不可比较。
- `tool_call_start` 必定早于对应 `tool_call_end`。
- `task_end` 不早于其所有 step 事件。
- `agent_done` 是最后一条业务事件。
- 事件发布可能延迟，但不会在 MySQL 中乱序。

## 7. 重放

`Last-Event-ID` 表示客户端最后成功处理的 seq。

- ID 大于当前最大 seq：从当前最大 seq 之后实时等待，并返回 `replay` 元信息。
- ID 小于保留窗口：返回 `410 EVENT_HISTORY_EXPIRED`，客户端可改为查询摘要。
- 同一 seq 不同 eventId：视为数据损坏，记录告警并拒绝继续。

Redis 清空不影响重放，因为历史在 MySQL。

## 8. 背压与限流

- 每连接最多允许 200 条待发送事件，超过则断开并要求重连。
- 每租户限制 SSE 连接数和每秒事件数。
- 慢客户端不阻塞 Worker 和 Outbox Relay。
- Redis Stream 设置最大长度和消费组清理策略。

## 9. 安全

- SSE 使用与 API 相同的认证；短期票据可通过 query 传递时必须限定 audience 和过期时间。
- 不通过 SSE 返回工具完整输入输出、密钥或内部堆栈。
- 产物通过独立下载接口提供，事件只包含 artifact ID 和安全元数据。
- 用户断开 SSE 不触发取消。

## 10. 示例

```json
{
  "schemaVersion": 1,
  "eventId": "evt_01JB...",
  "executionId": "exec_01JB...",
  "seq": 17,
  "type": "tool_call_start",
  "ts": "2026-11-26T10:03:00Z",
  "traceId": "0af7651916cd43dd8448eb211c80319c",
  "taskId": "task_research",
  "stepId": "task_research.tool.call_3",
  "payload": {
    "tool": "mcp:internal:web.search",
    "riskLevel": "low",
    "timeoutMs": 30000
  }
}
```
