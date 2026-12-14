# RFC-03 执行服务与 Dispatcher

## 1. 范围与职责
创建/查询/控制执行；把"创建业务记录"和"提交 Temporal"之间的窗口做成可恢复 dispatch。

## 2. 接口签名
```python
def create_execution(req, principal, idempotency_key) -> Execution
def get_execution(execution_id, principal) -> Execution
def pause/resume/cancel/input(execution_id, payload) -> None

class Dispatcher:
    def claim(self, limit=100) -> list[Dispatch]
    def submit(self, dispatch) -> None   # Temporal start, REJECT_DUPLICATE
    def mark_submitted(self, dispatch) -> None
```

## 3. 数据表
`executions`、`workflow_dispatches`、`idempotency_records`。

## 4. 状态机
- Execution：`PENDING → QUEUED → RUNNING → SUCCEEDED | FAILED | CANCELLED`，含 `PAUSING/PAUSED/NEEDS_ATTENTION`。
- Dispatch：`pending → submitting → submitted | failed | cancelled`。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 创建后提交前崩溃 | dispatch 补投 + 稳定 workflow ID |
| 重复提交 | `REJECT_DUPLICATE` |
| 提交前取消 | Dispatch 提交前复查 cancel 标记 |
| 幂等键复用不同请求 | 409 |

## 6. 测试点
- T-03-01 同 `Idempotency-Key` 返回同一 execution；不同摘要 409。
- T-03-02 创建后杀进程，重启 dispatch 补投成功。
- T-03-03 PENDING 取消不产生 workflow。
- T-03-04 重复提交不产生第二次执行。

## 7. 依赖
[harness](../harness.md)、[durable-runtime](../durable-runtime.md)、[state-machine](../state-machine.md)。
