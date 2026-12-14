# RFC-15 本地 Connector

## 1. 范围与职责
出站 wss、注册、心跳、工具桥、审批、outbox、重连补传。复用本地工具实现。

## 2. 接口签名
```ts
class Connector {
  connect(token: string): Promise<void>
  register(): Promise<RegisterAck>
  onToolCall(msg: ToolCall): Promise<void>
  onApprovalResult(msg: ApprovalResult): Promise<void>
  flushOutbox(): Promise<void>
}
```

## 3. 数据表（本地）
`memory.db`：`outbox(request_id, status, result)`、`handoff_state(execution_id, epoch, role)`。

## 4. 状态机
`connecting → registering → online → draining → offline`；重连回 `registering`。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 断线 | 结果进 outbox，重连补传 |
| 版本不兼容 | `PROTOCOL_VERSION_UNSUPPORTED` |
| 指纹漂移 | 重新注册/确认 |
| 重复请求 | `requestId` 去重 |

## 6. 测试点
- T-15-01 断线重连补传不重复。
- T-15-02 `resume.action` 三种分支正确。
- T-15-03 epoch 不匹配拒绝。
- T-15-04 审批指纹不符拒绝。

## 7. 依赖
[local-connector](../local-connector.md)、[protocol](../protocol.md)。
