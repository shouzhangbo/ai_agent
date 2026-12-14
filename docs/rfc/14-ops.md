# RFC-14 运维与可观测

## 1. 范围与职责
Compose 部署、启动顺序、备份、OTel、告警、运行手册。

## 2. 接口签名
```http
GET /healthz            # 依赖就绪
GET /metrics            # Prometheus
```
统一 trace 字段：`tenant_id/execution_id/workflow_id/activity_id/tool_call_id/trace_id`。

## 3. 数据表
无业务表；采集到 OTel/Prometheus/Loki。

## 4. 状态机
- 服务：`starting → healthy → unhealthy → restarted`
- 发布：`canary → rolling → complete | rollback`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| Worker 全挂 | 告警 + 恢复至少一个 Worker |
| outbox 积压 | 检查 Relay/Redis，降级轮询 |
| Temporal 故障 | 就绪检查 + 重启；恢复历史 |
| 升级不兼容 | Build ID 排空 + 回滚 |

## 6. 测试点
- T-14-01 启动顺序与就绪检查。
- T-14-02 滚动升级旧执行不中断。
- T-14-03 告警可下钻到 execution。
- T-14-04 备份恢复演练。

## 7. 依赖
[deployment](../deployment.md)、[observability](../observability.md)、[testing](../testing.md)。
