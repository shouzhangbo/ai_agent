# RFC-05 Activity 执行层

## 1. 范围与职责
LLM、MCP、文件、通知、`local_tool_call`。每个 Activity 有超时、重试策略、幂等键与结构化输出。

## 2. 接口签名
```python
@activity.defn
async def llm_call(req: LLMRequest) -> LLMResult: ...
@activity.defn
async def mcp_call(req: MCPCall) -> MCPResult: ...
@activity.defn
async def local_tool_call(req: LocalCall) -> LocalResult: ...
@activity.defn
async def append_event(evt: EventDraft) -> int: ...   # 返回 seq
@activity.defn
async def notify(req: NotifyRequest) -> None: ...
```

## 3. 数据表
`execution_steps`、`tool_invocations`、`local_invocations`、`idempotency_records`、`artifacts`。

## 4. 状态机
`PENDING → RUNNING → SUCCEEDED | FAILED | RESULT_UNKNOWN`；`RETRY_WAIT`。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 外部成功未入库 | `RESULT_UNKNOWN`，人工介入 |
| 超时/限流 | RetryPolicy + 幂等键 |
| 大输出 | 转存对象存储 + 摘要 |
| 重复执行 | `requestId`/幂等账本去重 |

## 6. 测试点
- T-05-01 Activity 重试不产生重复业务效果。
- T-05-02 心跳超时进入未知态。
- T-05-03 大输出转存且上下文只留摘要。
- T-05-04 `append_event` 分配连续 seq。

## 7. 依赖
[durable-runtime](../durable-runtime.md)、[mcp-tools](../mcp-tools.md)、[local-connector](../local-connector.md)。
