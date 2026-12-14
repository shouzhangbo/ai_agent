# TypeScript Connector 参考实现

对齐 [Local Connector 规范](../../docs/local-connector.md) 与 [protocol](../../docs/protocol.md)。
仅实现 `echo` 工具，用于验证注册/心跳/工具调用/断线补传。

```bash
cd integrations/connector-ts
npm install
CONNECTOR_URL="ws://localhost:8100/v1/devices/connect?token=dev:tenant-1:dev-1" npm start
```

正式接入应由 hzb_qoder 复用其现有工具实现，类型见
[contracts/codegen/ts/protocol.d.ts](../../contracts/codegen/ts/protocol.d.ts)。
