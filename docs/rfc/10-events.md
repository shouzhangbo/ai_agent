# RFC-10 事件与 SSE

## 1. 范围与职责
outbox、relay、SSE 重放、去重、限流。MySQL 是事实来源，Redis 只做分发。

## 2. 接口签名
```python
def append_event(tx, execution_id, draft) -> int   # 事务内，返回 seq
def relay_once(limit=100) -> int                   # FOR UPDATE SKIP LOCKED
async def sse_stream(execution_id, last_event_id) -> AsyncIterator[str]
```

## 3. 数据表
`events`（unique(execution_id, seq)）、`outbox`（event_id PK FK）。

## 4. 状态机
- Outbox：`unpublished → published`
- SSE：`replay → live → closed`；`expired(410)`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| Redis 清空 | 从 MySQL 重放/轮询 |
| 乱序/重复 | 按 seq 去重；缺口用 MySQL 校正 |
| 慢客户端 | 断开，不影响 Relay |
| 保留期外 | `410 EVENT_HISTORY_EXPIRED` |

## 6. 测试点
- T-10-01 seq 连续唯一，与状态同事务。
- T-10-02 重放与实时切换无漏洞。
- T-10-03 Redis 清空功能不中断。
- T-10-04 慢客户端不阻塞 Worker。

## 7. 依赖
[event-protocol](../event-protocol.md)、[protocol](../protocol.md)。
