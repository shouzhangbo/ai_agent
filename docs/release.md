# 发布与灰度

## 1. 发布单元

| 组件 | 节奏 | 回滚 |
|---|---|---|
| 云端 API/Worker/Dispatcher/Relay/Scheduler | 周更 | 镜像回滚 |
| 本地 Connector | 桌面版本 | 安装包回滚 |
| 契约 protocol | 随 MINOR | 兼容 N-1 |

## 2. 灰度批次

1. 内部租户（tenant-1）。
2. 5% 设备 cohort。
3. 25% → 50% → 100%。

每批观察：错误率、outbox lag、恢复次数、设备断连率、助理打扰反馈。

## 3. 开关

- 能力开关：`tool_bridge`、`handoff`、`assistant_auto_process`。
- Kill switch：关闭对应能力即回退到旧路径，不要求回滚二进制。

## 4. 发布门禁

- 单测/集成/契约一致性通过。
- `docker compose config`、迁移可执行。
- 安全校验（审批、SSRF、路径、跨租户）通过。
- 备份可恢复（DR 演练）。
- 灰度指标无异常后再扩大。

## 5. 回滚

- 云端回滚不要求本地回滚；本地回滚仍可通信（契约 N-1）。
- 破坏性变更需先排空旧执行或提供 fork 工具。

## 6. 待办

- 自动灰度编排与指标门禁接入 CI。
- 发布检查清单自动化。
