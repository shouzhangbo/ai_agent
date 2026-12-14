# RFC-17 本地面板 / 审批 / 通知

## 1. 范围与职责
渲染云端执行事件、审批卡、通知、设备管理。事件以云端 seq 为准。

## 2. 接口签名
```ts
type UiApi = {
  attachExecution(executionId: string): void
  renderEvent(event: CloudEvent): void
  showApproval(req: ApprovalRequest): Promise<Decision>
  notify(n: Notification): void
}
```

## 3. 数据表（本地）
UI 状态缓存；审批记录镜像（audit）。

## 4. 状态机
- 视图：`idle → streaming → done | error`
- 审批：`pending → approved | denied | expired`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 事件不一致 | 以云端 seq 校正 |
| 审批过期 | 标记 stale，拒绝执行 |
| 通知重复 | 去重键 |
| 断线 | 自动重连 + 重放 |

## 6. 测试点
- T-17-01 SSE 重连后事件不丢不重。
- T-17-02 stale 审批无法执行。
- T-17-03 通知去重。
- T-17-04 子 Agent 节点正确展示。

## 7. 依赖
[event-protocol](../event-protocol.md)、[local-connector](../local-connector.md)。
