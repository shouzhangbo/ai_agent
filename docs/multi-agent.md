# 多 Agent 与 DAG

## 1. 目标

支持一个主 Agent 将复杂任务拆成多个可独立恢复、并发执行和汇总的子任务。子 Agent 不是进程内协程，而是持久化工作流。

## 2. 计划模型

Planner 输出：

```json
{
  "version": 1,
  "goal": "生成市场分析报告",
  "tasks": [
    {
      "key": "collect_market",
      "title": "收集市场数据",
      "agentProfile": "researcher",
      "dependsOn": [],
      "input": {"topic": "AI agent"},
      "retryPolicy": {"maxAttempts": 3}
    },
    {
      "key": "analyze_competitors",
      "title": "分析竞品",
      "agentProfile": "researcher",
      "dependsOn": [],
      "input": {"topic": "AI agent"}
    },
    {
      "key": "write_report",
      "title": "撰写报告",
      "agentProfile": "writer",
      "dependsOn": ["collect_market", "analyze_competitors"],
      "input": {"format": "markdown"}
    }
  ],
  "maxParallelTasks": 3
}
```

## 3. 执行模型

```mermaid
flowchart TD
    R[Root Workflow] --> Q[DAG Scheduler]
    Q --> A[Task Workflow A]
    Q --> B[Task Workflow B]
    A --> J[Join]
    B --> J
    J --> C[Task Workflow C]
    C --> AG[Aggregate Step]
```

DAG Scheduler 在 Root Workflow 中运行，只做确定性计算：

1. 从 `plan_step` 的持久化结果读取 DAG，不读取会并发变化的 app 任务投影来决定控制流。
2. 根据持久化的子工作流 handle/result 和已完成 step 结果计算就绪任务。
3. 按任务优先级和创建顺序排序。
4. 在并发上限内以稳定 task workflow ID 启动任务工作流。
5. 持久化子工作流 handle/ID。
6. 等待任一完成结果。
7. 将结果写入 app 投影和事件，但后续分支只使用 workflow 输入与持久化 step/handle 结果。
8. 全部完成后进入 aggregate。

app schema 的 task status 用于查询和审计，不作为恢复重放时的调度事实来源。首期使用 Temporal child workflow + handle 实现父子协作。

## 4. 子 Agent 隔离

每个子 Agent 有：

- 独立 system prompt 和角色指令。
- 独立工具 allowlist。
- 独立 token/成本预算。
- 独立上下文窗口。
- 独立工作区路径。
- 独立最大运行时间。

共享信息通过结构化 `TaskResult` 传递，不共享可变 Python 对象。

```json
{
  "taskId": "task_...",
  "status": "SUCCEEDED",
  "summary": "已收集 12 条市场数据",
  "artifacts": ["art_..."],
  "structuredResult": {},
  "citations": []
}
```

## 5. Fan-out/Fan-in

- Fan-out：所有依赖满足的任务进入 READY。
- 并发槽位按 tenant + execution 两层限制。
- Fan-in：父工作流等待所有必需任务。
- 可选任务失败可被标记 SKIPPED，不阻塞必需任务。
- 汇总 step 获取所有成功任务的结构化结果和 artifact 引用。

## 6. 失败策略

| 策略 | 行为 |
|---|---|
| retry | 子工作流内部按 retry policy 重试 |
| continue | 记录失败，继续其他任务 |
| fallback | 启动备用 Agent 或工具 |
| needs_approval | 等待人工决策 |
| fail_fast | 请求父工作流取消其他任务 |

失败策略在计划中声明，不能由 LLM 在运行时任意扩大权限。

## 7. 取消传播

父取消时：

1. Root 读取所有未完成子工作流 ID；若 Root 正在暂停等待，先发送 resume 唤醒，再通过 Temporal cancellation scope 传播取消。
2. 标记任务 CANCELLING。
3. 向每个子工作流发送取消或调用框架取消。
4. 子工作流在下一个 step 边界停止。
5. 父等待子任务清理，再置 CANCELLED。

子工作流通过 Temporal child workflow 启动时，父级取消由 cancellation scope 自动传播；若子工作流通过独立 task queue 启动而非 child，则应用层负责遍历发送取消。

## 8. 恢复

暂停父执行时，Root 先把 pause signal 传播给所有未完成子工作流，等待子任务 PAUSED 后才把父业务状态置为 PAUSED。恢复时先恢复子任务，再恢复 Root，避免父工作流等待一个仍被取消的子任务。

- 每个子任务从自己的最后完成 step 恢复。
- 父工作流恢复后只根据持久化 plan、子工作流 ID/handle 和已完成 step 结果继续，不读取 app task status 决定启动或跳过。
- app task status 仅由 Reconciler 依据上述事实修复，供查询和审计。
- 子工作流已完成但父未收到结果时，通过 handle/result 查询补全。
- 已完成任务的产物和上下文不被重新生成。

## 9. 上下文管理

- 不在子 Agent 之间传递完整聊天历史。
- 每个子 Agent 只接收：目标、依赖结果摘要、artifact 引用和必要约束。
- 大文本放对象存储，上下文只保留引用。
- 使用 token 预算和自动摘要，超过预算时进入失败或人工处理。

## 10. 预算与配额

- 每执行 token 预算、工具调用预算、运行时长预算。
- 每租户并发执行、并发子任务、MCP QPS 和存储配额。
- 预算耗尽时停止启动新任务，并在安全边界汇总。
- 费用数据由 LLM step 和 tool invocation 记录，最终写入 execution。

## 11. 与 LangGraph 的关系

LangGraph 可以作为单个 Agent 内部纯计算循环的可选实现，但不能替代持久化 DAG 调度器。若使用：

- 每个 node 只做纯转换。
- 外部调用放到 Temporal activity。
- 不依赖 LangGraph checkpointer 承担跨重启真相。
- 首期可以不引入 LangGraph，直接使用普通 Python 状态机，降低复杂度。

## 12. 验收

- 并发上限在多个 Worker 下仍成立。
- 一个子 Agent 崩溃不影响其他子 Agent。
- 父工作流重启不重复启动子任务。
- 取消父执行后所有子任务最终到达终态。
- 子 Agent 无法访问未授权工具和其他租户工作区。
