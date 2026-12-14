# 云 + 本地双端联合开发与运行协调规范

> 云端：ai_agent（Python / Temporal / MySQL）。本地：hzb_qoder（TS / Mastra / Electron）。
> 本文回答三件事：**双端怎么联合开发**、**怎么联合执行任务**、**怎么协调**。
> 前置：[local-connector.md](local-connector.md)、[cloud-local-runtime.md](cloud-local-runtime.md)、[protocol.md](protocol.md)。

## 1. 原则

1. **契约优先**：接口以 JSON Schema 为唯一事实来源，两端代码由 schema 生成。
2. **两仓一契约**：云端仓、本地仓独立发布；契约单独版本化。
3. **云端可独立发布**：新增能力不得强制本地升级；本地至少兼容 `N-1`。
4. **单宿主 + epoch**：同一执行同一时刻只有一个推进者，杜绝双写。
5. **能力协商而非版本判断**：用 capabilities 决定功能可用，不用 `if version == x`。

## 2. 仓库与所有权

| 组件 | 仓库 | 语言 | 负责 |
|---|---|---|---|
| 云端控制面 / 工作流 / API | ai_agent | Python | 云端团队 |
| 本地 Connector / 工具 / UI | hzb_qoder | TypeScript | 本地团队 |
| 契约 schema / 生成代码 / 一致性用例 | contracts | 中立 | 双方共同 |
| 部署 / 运维 | ai_agent + hzb_qoder | — | 各自 |

推荐布局：

```text
contracts/
  protocol/
    envelope.schema.json
    messages/*.schema.json
    task-package.schema.json
  codegen/
    ts/            # 生成给 hzb_qoder
    py/            # 生成给 ai_agent（pydantic）
  fixtures/        # 黄金消息样本
  conformance/     # 双端一致性测试
```

契约分发：发布 `@hzb/agent-protocol`（npm）与 `hzb-agent-protocol`（PyPI），两端**锁定同一次要版本**。

## 3. 契约优先开发流程

```text
RFC（动机/兼容影响）→ 改 protocol.md → 改 JSON Schema
  → 生成 ts/py → 两端实现 → 跑 conformance → 灰度 → 发布
```

- **Schema 是权威**：文档改完必须同步 schema；CI 检查两者漂移。
- **生成代码入库**：codegen 产物提交仓库，CI 校验"生成是否最新"。
- **破坏性变更检测**：CI 对比上一版 schema，新增必填字段/删除字段/改语义即判 breaking。
- **黄金样本**：每个消息类型至少 2 个 fixtures（正常 + 边界），双端都必须能解析。

## 4. 版本与兼容

- `protocolVersion = MAJOR.MINOR`。
- 连接协商：`register` 声明 `protocolVersion` 与 `capabilities`；`register_ack` 返回 `agreedProtocolVersion`。
- 兼容窗口：云端支持 `{N, N-1}`，本地支持 `{N, N-1}`。
- 能力开关：`capabilities: ["tool_bridge", "handoff", "memory_share"]`，按能力降级，不按版本猜。
- 弃用：MINOR 弃用至少提前 2 个本地版本公告；MAJOR 需双方同时升级。

兼容矩阵（CI 必跑）：

| 云端 | 本地 N | 本地 N-1 |
|---|---|---|
| 云端 N | 必须通过 | 必须通过 |
| 云端 N-1 | 必须通过 | 必须通过 |

## 5. 发布与灰度

- 云端：可周更；每次发布带 `application_version`。
- 本地：桌面版本节奏；至少支持向前兼容一个云端版本。
- 灰度：按设备 cohort（如 5% → 25% → 100%）；能力用开关控制，可随时 kill switch。
- 回滚：云端回滚不要求本地回滚；本地回滚必须仍能与云端通信（契约向后兼容）。

## 6. 联调环境

| 工具 | 用途 |
|---|---|
| `mock-cloud` | 本地开发：模拟 register/tool_call/approval/handoff |
| `mock-local` | 云端开发：模拟工具执行、断线、指纹漂移 |
| `fixtures/` | 黄金消息，双端回放 |
| `conformance` | 双端消息编解码一致性 |
| e2e harness | 真云端 + 真 Connector 的全链路 |

## 7. 运行时协调模型

### 7.1 角色

| 角色 | 所在 | 职责 |
|---|---|---|
| 协调者（Coordinator） | 云端 | 决定宿主、调度、重试、交接 |
| 调度器（Scheduler） | 云端 | cron、occurrence、无人值守 |
| 设备网关（Device Gateway） | 云端 | 设备连接、路由、限流 |
| 本地监督者（Supervisor） | 本地 | 工具并发、审批、outbox、心跳 |
| 执行器（Executor） | 本地 | 实际工具执行 |

### 7.2 宿主状态机

```mermaid
stateDiagram-v2
    [*] --> CLOUD_HOSTED
    CLOUD_HOSTED --> HANDING_OFF: handoff_request
    LOCAL_HOSTED --> HANDING_OFF: handoff_request
    HANDING_OFF --> LOCAL_HOSTED: accepted
    HANDING_OFF --> CLOUD_HOSTED: accepted
    HANDING_OFF --> CLOUD_HOSTED: rejected/timeout（回滚源宿主）
    CLOUD_HOSTED --> SUSPENDED: 用户暂停
    LOCAL_HOSTED --> SUSPENDED: 用户暂停
    SUSPENDED --> CLOUD_HOSTED: 恢复
    SUSPENDED --> LOCAL_HOSTED: 恢复
```

### 7.3 设备状态机

```text
REGISTERING -> ONLINE -> DRAINING -> OFFLINE
ONLINE -> REVOKED
OFFLINE -> ONLINE (重连)
```

### 7.4 协调原语

| 原语 | 作用 |
|---|---|
| heartbeat | 在线检测（15s，3 次丢失离线） |
| lease/epoch | 单宿主栅栏，拒绝旧 epoch |
| signal | pause / resume / user_input |
| approval | 副作用确认，绑定指纹 |
| cancel | 取消在途调用 |
| handoff | 执行所有权迁移 |
| outbox + requestId | 断线补传与幂等 |

### 7.5 调度与设备选择

- 定时/无人值守：**只有云端**。
- 交互/隐私：本地。
- 设备选择：**单设备起步**；多设备后置（按能力 + 负载 + 在线）。
- 并发：每设备并发上限、每工具并发上限，云端与本地双重限流。

## 8. 双端任务执行链路

```mermaid
sequenceDiagram
  participant U as 用户
  participant C as 云端 Coordinator
  participant L as 本地 Supervisor
  U->>C: 发起执行（或桌面发起后交接）
  C->>C: 规划 / 选择宿主
  loop 需要本地能力
    C->>L: tool_call(epoch)
    L->>L: 审批 + 执行 + outbox
    L-->>C: tool_result
    C->>C: 落账 + 事件
  end
  alt 需要长时/定时
    C->>L: handoff_request（本地→云端）
    L-->>C: package + ack
  end
  C-->>U: 汇总结果
```

## 9. 状态同步与恢复

- **事件**：本地只提议，云端分配 `seq` 并落库。
- **结果**：本地 outbox，云端幂等落库（`requestId`）。
- **重连**：`register.pendingRequestIds` + `resume.action` 对账。
- **交接**：TaskPackage + `packageSha256`，目标确认后 `epoch++`。

### 9.1 故障矩阵

| 故障 | 检测 | 处理 |
|---|---|---|
| 本地离线 | 心跳超时 | `DEVICE_OFFLINE`，activity 重试/超时 → `NEEDS_ATTENTION` |
| 云端离线 | 本地连接断开 | 当前工具继续，结果进本地 outbox，重连补传 |
| 网络分区 | 双向不可达 | epoch 栅栏；非宿主消息拒绝 |
| 重复投递 | 幂等键 | `requestId` / `clientEventId` 去重 |
| 脑裂 | 双宿主 | 单宿主 + epoch，旧 epoch 拒绝 |
| 交接中崩溃 | 目标未 ack | 源宿主原 epoch 继续（回滚） |
| 审批过期 | 超时 | 默认拒绝 |
| 工具漂移 | 指纹不符 | 重新确认，未确认不执行 |

## 10. 上下文与记忆协调

沿用 [cloud-local-runtime.md §5–§6](cloud-local-runtime.md#5-上下文交换)：

- 系统提示词不互相注入；只传 `systemPromptRef`。
- 任务状态完整传递；历史只传摘要 + 引用。
- 工具结果只传摘要 + `artifactRef`。
- 记忆默认不同步；画像本地权威；写权归人；删除 tombstone 传播。

## 11. 安全协调

- 设备令牌握手；吊销即断连。
- 工具白名单 + 指纹；审批绑定指纹。
- 路径/敏感文件本地强制；云端不信任本地描述。
- 消息大小/速率限制；审计不含正文。
- 云端与本地分别做租户/设备隔离。

## 12. 落地里程碑（P2）

| 阶段 | 交付 |
|---|---|
| M1 契约冻结 | protocol v1.0 schema + ts/py 生成 + fixtures + mock-cloud/mock-local |
| M2 工具桥 | register/heartbeat/tool_call/result/event + 审批 + 断线补传 |
| M3 交接 | TaskPackage + handoff_request/ack + epoch 栅栏 + 回滚 |
| M4 上下文/记忆 | 引用交换 + 历史回源 + 记忆授权（只读镜像） |
| M5 多设备/灰度 | 设备选择、cohort 灰度、kill switch（后置） |

## 13. 风险与待定

| 风险/待定 | 说明 |
|---|---|
| 契约漂移 | 靠 CI 生成检查 + conformance 兜底 |
| 本地版本碎片 | 兼容 N-1，能力降级而非报错 |
| 交接复杂度 | 先只做手动交接，策略触发后置 |
| 多设备一致性 | 单设备起步，避免早期复杂度 |
| 契约分发方式 | npm+PyPI vs submodule，M1 定 |

## 14. 接入点

- [protocol.md](protocol.md)：消息与 TaskPackage。
- [local-connector.md](local-connector.md)：设备与工具桥。
- [cloud-local-runtime.md](cloud-local-runtime.md)：宿主/上下文/记忆。
- [roadmap.md](roadmap.md)：P2 交付。
- [testing.md](testing.md)：故障注入与一致性测试。