# RFC-12 个人助理

## 1. 范围与职责
Event Inbox、Router、目标、承诺、提醒、草稿、通知。默认建议级 L1，对外不自动发送。

## 2. 接口签名
```python
def ingest(source, event) -> InboxId          # 去重
def route(inbox_id) -> GoalRef               # 规则 + LLM
def on_event(goal, event) -> ActionResult
def scan_commitments(now) -> list[Reminder]  # 定时巡检
def propose_draft(commitment) -> Draft        # 需审批
def notify(reminder, channel) -> None
```

## 3. 数据表
`event_inbox`、`assistant_goals`、`assistant_commitments`、`assistant_reminders`、`assistant_actions`、`assistant_preferences`。

## 4. 状态机
- Inbox：`received → routed → processed | ignored | failed`
- Commitment：`open → due → done | cancelled | overdue`
- Action：`proposed → approved | denied → executed | failed`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 打扰过度 | 静默时段 + 日上限 + 去重 + 合并日报 |
| 承诺误抽取 | 置信度阈值，低置信只建议 |
| 注入 | 事件内容不可信，不扩大权限 |
| 重复通知 | dedupe_key + 状态机 |

## 6. 测试点
- T-12-01 同事件重复投递只处理一次。
- T-12-02 静默时段与日上限生效。
- T-12-03 对外发送必须审批。
- T-12-04 低置信不自动行动。
- T-12-05 提醒去重与升级。

## 7. 依赖
[personal-assistant](../personal-assistant.md)、[08-tools](08-tools.md)、[10-events](10-events.md)。
