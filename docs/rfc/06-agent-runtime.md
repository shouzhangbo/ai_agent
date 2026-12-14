# RFC-06 AgentRuntime

## 1. 范围与职责
Planner、Agent Loop、Context、Memory、Evaluator、Aggregator、多 Agent。纯计算 + 调 Activity，不直接访问网络。

## 2. 接口签名
```python
def plan(state: TaskState) -> Plan
def next_step(state: TaskState) -> StepDecision   # llm | tool | wait | done
def evaluate(state: TaskState) -> EvalResult      # coverage, gaps
def aggregate(results: list[TaskResult]) -> FinalResult

def build_context(state: TaskState, budget: Budget) -> Prompt
def recall(state: TaskState) -> MemoryBlock
```

## 3. 数据表
`execution_steps`、`context_snapshots`、`assistant_preferences`（偏好读取）。

## 4. 状态机
`planning → executing → evaluating → aggregating → done`；循环停止：`done | no_progress | step_guard | timeout`。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 上下文爆窗 | token 预算、历史裁剪、压缩 |
| 循环不收敛 | `no_progress`/`step_guard` |
| 验收误判 | 叶子证据 + 覆盖确认 |
| 计划漂移 | `update-plan`，计划≠证据 |

## 6. 测试点
- T-06-01 超预算按 history→memory→skill 丢序且可审计。
- T-06-02 连续无新证据触发 `no_progress`。
- T-06-03 委派包装不算叶子证据。
- T-06-04 计划完成不等于验收通过。
- T-06-05 子 Agent 上下文隔离。

## 7. 依赖
[harness](../harness.md)、[multi-agent](../multi-agent.md)、[cloud-local-runtime](../cloud-local-runtime.md)。
