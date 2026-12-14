# RFC-01 接入层

## 1. 范围与职责
REST、SSE、Webhook 验签、Device Gateway 入口。不承载长循环，不直接启动 workflow。

## 2. 接口签名
```http
POST /v1/executions
GET  /v1/executions/{id}
GET  /v1/executions/{id}/steps
GET  /v1/executions/{id}/events          # SSE, Last-Event-ID
POST /v1/executions/{id}/input
POST /v1/executions/{id}/pause|resume|cancel
POST /v1/webhooks/{source}               # 验签 + 去重
GET  /v1/devices/connect                 # upgrade -> wss
```

## 3. 数据表
只读 `executions`、`events`；写 `idempotency_records`（请求幂等）。

## 4. 状态机
- 连接：`idle → authenticated → streaming → closed`
- Webhook：`received → verified → accepted | rejected`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 慢客户端 | 背压上限 200，超限断开 |
| Webhook 重放 | HMAC + timestamp + nonce 去重 |
| SSE 漏事件 | 先 MySQL 重放，再 Redis 实时，seq 校正 |
| 认证失败 | 401，不泄露资源存在性 |

## 6. 测试点
- T-01-01 断线重连 `Last-Event-ID` 不丢不重。
- T-01-02 历史过保留期返回 `410`。
- T-01-03 慢客户端被断开且不影响 Worker。
- T-01-04 Webhook 错签/重放被拒。
- T-01-05 跨租户查询返回 404。

## 7. 依赖
[mvp](../mvp.md)、[api-contract](../api-contract.md)、[event-protocol](../event-protocol.md)。
