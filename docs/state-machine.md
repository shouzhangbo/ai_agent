# 状态机

## 1. 状态分层

平台存在三层状态，不能混用：

1. **业务执行状态**：用户看到的 execution 状态。
2. **任务状态**：DAG 节点的执行状态。
3. **运行时状态**：Temporal 工作流、activity、task queue 和 schedule 的状态。

业务状态是投影，不是 Temporal 内部状态的逐字复制。

## 2. Execution 状态

```mermaid
stateDiagram-v2
    [*] --> PENDING: 创建
    PENDING --> QUEUED: 提交 Temporal
    PENDING --> CANCELLING: 提交前取消
    PENDING --> CANCELLED: dispatch 已取消且尚未提交
    QUEUED --> RUNNING: Worker 领取
    QUEUED --> CANCELLING: 排队时取消
    RUNNING --> WAITING_USER: 需要输入/审批
    RUNNING --> RECOVERING: Worker 重启后恢复
    RECOVERING --> RUNNING: 恢复完成
    RECOVERING --> NEEDS_ATTENTION: 外部结果未知
    WAITING_USER --> RUNNING: 收到输入
    RUNNING --> WAITING_TIMER: 持久化等待
    WAITING_TIMER --> RUNNING: 定时到达
    RUNNING --> PAUSING: 请求暂停
    WAITING_USER --> PAUSING: 请求暂停
    WAITING_TIMER --> PAUSING: 请求暂停
    PAUSING --> PAUSED: 到达安全边界
    PAUSED --> RUNNING: 收到 resume signal
    PAUSING --> CANCELLING: 暂停期间取消
    RUNNING --> CANCELLING: 请求取消
    WAITING_USER --> CANCELLING: 请求取消
    WAITING_TIMER --> CANCELLING: 请求取消
    PAUSED --> CANCELLING: 请求取消
    CANCELLING --> CANCELLED: 子任务清理完成
    RUNNING --> SUCCEEDED: 汇总完成
    RUNNING --> FAILED: 不可恢复错误
    RUNNING --> NEEDS_ATTENTION: 外部结果未知
    NEEDS_ATTENTION --> RUNNING: 信号唤醒原执行
    NEEDS_ATTENTION --> FAILED: 人工终止
```

| 状态 | 含义 | 是否占用 Worker |
|---|---|---|
| PENDING | 已创建，尚未可靠提交 | 否 |
| QUEUED | 已进入持久化队列 | 否 |
| RUNNING | 正在执行或可立即恢复 | 是，等待 durable message 时可能不占执行线程 |
| RECOVERING | Worker 重启后正在根据 Temporal 历史恢复 | 是 |
| WAITING_USER | 等待人工输入或审批 | 否 |
| WAITING_TIMER | 等待 durable timer | 否 |
| PAUSING | 暂停请求已记录 | 当前 step 可能仍占用 |
| PAUSED | 在安全边界停止 | 否 |
| CANCELLING | 正在传播取消 | 部分子任务可能仍运行 |
| CANCELLED | 已终止 | 否 |
| SUCCEEDED | 成功完成 | 否 |
| FAILED | 失败终态 | 否 |
| NEEDS_ATTENTION | 外部副作用结果未知，需人工决策 | 否 |

## 3. Task 状态

```text
PENDING -> READY -> RUNNING -> SUCCEEDED
PENDING -> CANCELLING -> CANCELLED
READY -> CANCELLING -> CANCELLED
READY -> SKIPPED
READY -> PAUSING -> PAUSED -> READY
RUNNING -> WAITING_USER -> RUNNING
RUNNING -> WAITING_USER -> PAUSING -> PAUSED -> READY
RUNNING -> WAITING_USER -> CANCELLING -> CANCELLED
RUNNING -> RETRY_WAIT -> READY
RUNNING -> RETRY_WAIT -> CANCELLING -> CANCELLED
RUNNING -> FAILED
RUNNING -> PAUSING -> PAUSED -> READY
RUNNING -> PAUSING -> CANCELLING -> CANCELLED
PAUSED -> CANCELLING -> CANCELLED
FAILED -> READY (显式重试)
```

依赖全部满足后，任务从 PENDING 变为 READY。任务开始前再次原子检查依赖和并发配额，避免重复启动。子任务暂停使用 PAUSING/PAUSED；恢复后回到 READY，由 Worker 从最后完成 step 继续。

## 4. Step 状态

```text
PENDING -> RUNNING -> SUCCEEDED
                  |-> RETRY_WAIT -> RUNNING
                  |-> FAILED
                  |-> RESULT_UNKNOWN
PENDING -> CANCELLING -> CANCELLED
RUNNING -> CANCELLING -> CANCELLED (在安全边界)
RESULT_UNKNOWN -> SUCCEEDED (查询到提供方结果)
RESULT_UNKNOWN -> RUNNING (确认可安全重试)
```

Step 状态是业务可观测投影；每个 step 对应一个 Temporal Activity。Temporal 自己保存更细的执行历史；app schema 只保留需要查询和审计的字段。

## 5. 审批/HITL 状态

```text
WAITING -> APPROVED -> CONSUMED
        -> REJECTED -> CONSUMED
        -> EXPIRED -> CONSUMED
        -> CANCELLED -> CONSUMED
```

- 同一 approval 只能消费一次。
- 输入通过 stable message ID 去重。
- 审批超时后 workflow 根据策略继续、失败或进入人工处理。

## 6. Schedule 状态

```text
ACTIVE <-> PAUSED
ACTIVE -> DISABLED
PAUSED -> DISABLED
```

每次触发生成 schedule_run：

```text
SCHEDULED -> CLAIMED -> EXECUTION_CREATED -> SUCCEEDED
                     -> SKIPPED
                     -> FAILED
```

`CLAIMED` 通过唯一键原子获取，防止多个 Scheduler 同时创建同一 occurrence。

## 7. 控制操作语义

| API 操作 | 允许状态 | 结果 |
|---|---|---|
| pause | RUNNING, WAITING_USER, WAITING_TIMER, PAUSED | PAUSING；已 PAUSED 时保持 PAUSED |
| resume | PAUSED, NEEDS_ATTENTION | RUNNING（发送 resume signal，就地继续） |
| cancel | 所有非终态 | CANCELLING；PENDING 且尚未提交时直接取消 dispatch 并进入 CANCELLED |
| retry | FAILED, NEEDS_ATTENTION | 新 execution 或显式恢复 |
| input | WAITING_USER | 写入输入并恢复 RUNNING |
| trigger schedule | ACTIVE, PAUSED | 手动 occurrence |

重复控制请求必须幂等。例如重复 pause 不产生第二个 signal，重复 cancel 不改变终态。

PENDING 执行取消时没有 Root Workflow 可接收 signal：API 将 dispatch 置为 cancelled，Dispatcher 提交前再次检查，确保不会补投已取消执行；若工作流已提交则走正常 CANCELLING 路径。

## 8. 取消传播

1. 父 execution 设置 CANCELLING。
2. 如果 Root 仍在运行，向 Root Workflow 发送取消（Temporal cancellation）；若 Root 正在暂停等待，先发送 resume 唤醒再取消，由 Temporal cancellation scope 传播到子工作流。
3. Root 或 Controller 将未完成任务标记为 CANCELLING。
4. 根据 app schema 持久化的子工作流 ID 对每个子工作流执行取消，可选择递归取消。
5. 当前不可中断 step 等待结束或超时。
6. 所有子任务到达终态后，父状态置为 CANCELLED。
7. 已产生事件和产物保留，不删除审计记录。

## 9. 一致性规则

- 业务状态变化与对应 outbox 事件在同一数据库事务提交。
- 不使用“先更新状态，后异步写事件”的非事务路径。
- Temporal 执行历史是“代码实际完成到哪一步”的权威；app schema 是业务状态、事件和审计投影的权威。
- 两者不一致时，Reconciler 根据 Temporal 已完成 activity、子工作流和持久化输入重新计算业务投影，不反向修改 Temporal 历史。
- 暂停是“业务 PAUSED + 工作流在等 resume signal”，不再有业务 PAUSED 与运行时 CANCELLED 的映射；恢复前必须确认子工作流已收到 resume。
- 状态机转换必须校验当前状态，使用 `UPDATE ... WHERE status = expected` 防止并发覆盖。
