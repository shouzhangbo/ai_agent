# RFC-13 数据与存储

## 1. 范围与职责
MySQL（业务 + Temporal 持久化）、Redis、MinIO；Alembic 只管理业务库。

## 2. 接口签名
```python
class Repository:
    def get_execution(self, tenant_id, execution_id) -> Execution
    def list_events(self, tenant_id, execution_id, after_seq, limit) -> list[Event]
    def claim_dispatches(self, limit) -> list[Dispatch]   # FOR UPDATE SKIP LOCKED
```
所有方法强制 `tenant_id` 参数。

## 3. 数据表
业务：`executions/execution_steps/events/outbox/workflow_dispatches/idempotency_records/approvals/artifacts`。
工具/协同/助理表见各 RFC。Temporal 库由 Temporal 管理。

## 4. 状态机
- Migration：`up → verified`；`down` 仅限未上线。
- Backup：`full → wal/binlog → verified`。

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| TEXT 建唯一索引失败 | 索引列用 `varchar/char` |
| 跨库事务 | 不跨；outbox 与状态同库 |
| 恢复不一致 | 业务库与 Temporal 库同时间点恢复 |
| 慢查询 | 复合索引 + 读副本 |

## 6. 测试点
- T-13-01 全部 migration 可重复执行。
- T-13-02 唯一/外键约束生效。
- T-13-03 备份恢复到一致时间点。
- T-13-04 复合键阻止跨租户引用。

## 7. 依赖
[data-model](../data-model.md)、[deployment](../deployment.md)。
