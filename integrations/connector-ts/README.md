# TypeScript Connector 参考实现

对齐 [Local Connector 规范](../../docs/local-connector.md) 与 [protocol](../../docs/protocol.md)。

能力：

- 注册/心跳/断线重连
- `tool_call` 执行与 `tool_result` 回传，透传 `executionId`/`epoch`
- outbox + pendingCalls 落盘（`CONNECTOR_STATE_FILE`），支持 `resend_result` / `retry_call`
- `cancel` → `cancel_ack`
- 内置工具：`echo`、`system.info`

```bash
cd integrations/connector-ts
npm install
CONNECTOR_URL="ws://localhost:8100/v1/devices/connect?token=dev:tenant-1:dev-1" npm start
```

正式接入应由 hzb_qoder 复用其现有工具实现，把 `tools` 替换为真实工具表；
类型见 [contracts/codegen/ts/protocol.d.ts](../../contracts/codegen/ts/protocol.d.ts)。
