# ADR-0005: 多 Agent 使用持久化子工作流和 DAG

## Status

Accepted

## Context

旧项目是单线串行任务循环，无法并发子代理，也无法独立恢复某个子任务。新需求要求 DAG、fan-out/fan-in、多 Agent 协作和父级取消。

## Decision

- Planner 输出带稳定 task key 和依赖的 DAG。
- 每个 task 映射为独立 Task Workflow。
- Root Workflow 负责就绪计算、并发槽位、等待和汇总。
- 子 Agent 使用独立上下文、工具权限和预算。
- 子工作流 ID 和执行关系持久化到 app schema。
- 父取消显式传播到所有未完成子工作流。

## Consequences

### Positive

- 子任务独立恢复，父级重启不重复启动。
- 并发上限可以跨 Worker 实施。
- 权限和上下文天然隔离。
- 失败策略可以按节点配置。

### Negative

- 工作流树和取消逻辑更复杂。
- 父工作流需要处理子结果丢失和重复通知。
- DAG 越大，调度和可观测性要求越高。

### Neutral

- 首期可使用 Temporal child workflow + handle，不强制依赖某一 child API。
- 汇总只消费结构化结果和 artifact 引用。

## Alternatives Considered

### 进程内 asyncio.gather

实现简单，但进程崩溃后全部丢失，无法满足步骤级恢复。

### 单工作流内并发协程

无法独立取消、恢复和追踪子任务。

### 每个子 Agent 独立微服务

运维和部署成本过高，与模块化单体方向冲突。

## References

- https://docs.temporal.io/develop/python/core-application#child-workflows
- https://docs.temporal.io/develop/python/core-application
