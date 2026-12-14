# RFC-07 Harness 控制面

## 1. 范围与职责
Dispatch、Lifecycle、Recovery、Policy、Budget、Scheduler、Event、Audit、Observability 的云端控制逻辑。

## 2. 接口签名
```python
def start_workflow(workflow_id, input) -> Handle
def signal(workflow_id, name, arg) -> None
def cancel(workflow_id) -> None
def query(workflow_id, name) -> Any
def append_event(tx, execution_id, draft) -> int
def update_projection(execution_id, patch) -> None

def decide(action, context) -> PolicyDecision   # allow/deny/approval
def check_budget(tenant_id, execution_id, delta) -> BudgetDecision
```

## 3. 数据表
`workflow_dispatches`、`events`、`outbox`、`approvals`、`idempotency_records`、`usage_records`（新增）。

## 4. 状态机
- Dispatch：`pending → submitting → submitted | failed | cancelled`
- 恢复：`RUNNING → RECOVERING → RUNNING | NEEDS_ATTENTION`
- 对账：`CONSISTENT | MISMATCH → RECONCILING → RECONCILED`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 投影与 Temporal 不一致 | Reconciler 以 Temporal 为准修复 |
| 预算失控 | 硬上限 + 原子占用 |
| 暂停后不释放 | 业务 PAUSED + signal 等待 |
| 事件丢失 | 事务内写 events+outbox |

## 6. 测试点
- T-07-01 Reconciler 修复错误投影且不改 Temporal。
- T-07-02 预算耗尽停止启动新任务。
- T-07-03 pause/cancel 幂等。
- T-07-04 高风险工具无审批即拒绝。

## 7. 依赖
[harness](../harness.md)、[durable-runtime](../durable-runtime.md)、[security](../security.md)。
