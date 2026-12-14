# RFC-09 设备协同（Gateway / 桥 / 交接）

## 1. 范围与职责
Device Gateway、`local_tool_call` 工具桥、审批桥、执行交接（epoch 栅栏）。

## 2. 接口签名
```python
def route_tool_call(device_id, call: ToolCall) -> ToolResult
def on_register(msg: Register) -> RegisterAck
def on_tool_result(msg: ToolResult) -> None
def request_handoff(execution_id, to_host) -> HandoffAck
```
消息契约见 [protocol.md](../protocol.md)。

## 3. 数据表
`devices`、`device_tools`、`local_invocations`、`handoffs`。
`executions` 增 `host_type/host_device_id/host_epoch`。

## 4. 状态机
- 设备：`REGISTERING → ONLINE → DRAINING → OFFLINE | REVOKED`
- 宿主：`CLOUD_HOSTED / LOCAL_HOSTED / HANDING_OFF / SUSPENDED`
- 交接：`REQUESTED → ACCEPTED → COMPLETED | REJECTED | ROLLED_BACK`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 设备离线 | 心跳超时 → 重试/`NEEDS_ATTENTION` |
| 重复投递 | `requestId` 去重 |
| 脑裂 | 单宿主 + epoch 拒绝旧消息 |
| 交接崩溃 | 目标未 ack → 源宿主原 epoch 继续 |
| 审批漂移 | 指纹不符 → `APPROVAL_STALE` |

## 6. 测试点
- T-09-01 重连补传结果不重复。
- T-09-02 旧 epoch 消息被拒。
- T-09-03 交接拒绝回滚。
- T-09-04 审批指纹变更零副作用。
- T-09-05 设备吊销后拒绝调用。

## 7. 依赖
[local-connector](../local-connector.md)、[cloud-local-runtime](../cloud-local-runtime.md)、[protocol](../protocol.md)。
