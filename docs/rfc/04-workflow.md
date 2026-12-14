# RFC-04 工作流编排

## 1. 范围与职责
Root/Task/Assistant/Schedule Workflow。只做确定性编排，所有副作用在 Activity。

## 2. 接口签名
```python
@workflow.defn
class RootWorkflow:
    @workflow.signal
    def pause(self) -> None: ...
    @workflow.signal
    def resume(self) -> None: ...
    @workflow.signal
    def user_input(self, value) -> None: ...
    @workflow.run
    async def run(self, input: dict) -> dict: ...

# 子工作流
await workflow.execute_child_workflow(TaskWorkflow.run, task_input, id=task_wf_id)
# Activity
await workflow.execute_activity(llm_call, req, start_to_close_timeout=...)
```

## 3. 数据表
不直接写表；通过 Activity 写 `execution_steps/events`。

## 4. 状态机
- 宿主：`CLOUD_HOSTED / LOCAL_HOSTED / HANDING_OFF / SUSPENDED`
- 暂停：signal → `wait_condition(_resumed)`；恢复就地继续。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 非确定性回放 | 禁 `datetime.now/random/网络`；用 `workflow.now/random` |
| 历史过长 | `continue_as_new` |
| 版本变更 | `get_version`/patch + Build ID |
| 交接崩溃 | 目标未 ack 则源宿主原 epoch 继续 |

## 6. 测试点
- T-04-01 历史重放确定性。
- T-04-02 `continue_as_new` 后状态不丢。
- T-04-03 signal 暂停/恢复不重跑已完成 Activity。
- T-04-04 子工作流取消传播。
- T-04-05 交接拒绝回滚。

## 7. 依赖
[durable-runtime](../durable-runtime.md)、[multi-agent](../multi-agent.md)、[cloud-local-runtime](../cloud-local-runtime.md)。
