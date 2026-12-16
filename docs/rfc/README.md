# 模块 RFC 索引

> 总纲见 [technical-design.md](../technical-design.md)。本目录把总纲拆成**一模块一页**的可执行 RFC。
> 每页固定结构：范围与职责 / 接口签名 / 数据表 / 状态机 / 失败模式 / 测试点 / 依赖。
> 状态：Draft v1.0。实现以 RFC 为准，测试点即验收用例来源。

## 模块列表

| RFC | 模块 | 层 |
|---|---|---|
| [01](01-access.md) | 接入层（API/SSE/Webhook/设备入口） | 云 L0 |
| [02](02-auth-tenant.md) | 认证与租户 | 云 L1 |
| [03](03-execution.md) | 执行服务与 Dispatcher | 云 L1 |
| [04](04-workflow.md) | 工作流编排 | 云 L2 |
| [05](05-activity.md) | Activity 执行层 | 云 L3 |
| [06](06-agent-runtime.md) | AgentRuntime | 云 L3 |
| [07](07-harness.md) | Harness 控制面 | 云 L3 |
| [08](08-tools.md) | 工具系统（MCP/Skill/Builtin） | 云 L4 |
| [09](09-device.md) | 设备协同（Gateway/桥/交接） | 云 L4 |
| [10](10-events.md) | 事件与 SSE | 云 L4 |
| [11](11-context-memory.md) | 上下文与记忆 | 云 L4 |
| [12](12-assistant.md) | 个人助理 | 云 L4 |
| [13](13-data.md) | 数据与存储 | 云 L5 |
| [14](14-ops.md) | 运维与可观测 | 云 L6 |
| [15](15-local-connector.md) | 本地 Connector | 本地 |
| [16](16-local-tools.md) | 本地工具执行器 | 本地 |
| [17](17-local-ui.md) | 本地面板/审批/通知 | 本地 |
| [18](18-contracts.md) | 契约与联合开发 | 共享 |
| [19](19-agent-sdk.md) | Agent SDK 技术选型与协议设计 | 对外 SDK |

## 约定

- 接口签名：云端 Python（Temporal/FastAPI），本地 TypeScript。
- 表名与 [data-model.md](../data-model.md) 一致；新表在 RFC 内标注。
- 状态机只列关键迁移；完整状态见 [state-machine.md](../state-machine.md)。
- 测试点编号 `T-xx-nn` 可直接映射到测试用例。
- `epoch` 栅栏、幂等键、租户谓词是全局约束，各 RFC 不重复展开。
