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
def notify(notification_id) -> None          # 经 NotificationRouter 投递（Web / hzb_qoder / 插件）
def route_channels(prefs, notification) -> list[Channel]
def connect_source(kind, config) -> ConnectionId  # 邮箱/日历/GitHub，用户配置后显式开启
def sync_connection(connection_id) -> int     # 仅 enabled 连接增量拉取
```

## 3. 数据表
`event_inbox`、`assistant_goals`、`assistant_commitments`、`assistant_reminders`、`assistant_actions`、`assistant_preferences`、`assistant_notifications`、`capability_connections`。

## 3.1 通知渠道

- 内置 `web`（项目 Web 通知中心）、`hzb_qoder`（本地配置开启后经 Gateway 推送），以及 `plugin` 渠道（通常 IM，由插件 manifest/动作声明，用户配置凭据后启用）。
- 渠道可插拔，偏好里配置已启用渠道与路由；投递记录按渠道分行，支持重试与部分失败。
- 早报/日报不内置，用户直接在 Temporal Schedule 定时任务中配置。

## 4. 状态机
- Inbox：`received → routed → processed | ignored | failed`
- Commitment：`open → due → done | cancelled | overdue`
- Action：`proposed → approved | denied → executed | failed`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 打扰过度 | 静默时段 + 日上限 + 去重 + 合并摘要 |
| 承诺误抽取 | 置信度阈值，低置信只建议 |
| 注入 | 事件内容不可信，不扩大权限 |
| 重复通知 | dedupe_key + 状态机 |
| 单渠道故障 | 按渠道记录投递状态并独立重试，不阻塞其他渠道 |
| 邮箱未配置被误轮询 | 连接能力默认未开启；只有用户配置并启用后才拉取/入箱 |

## 6. 测试点
- T-12-01 同事件重复投递只处理一次。
- T-12-02 静默时段与日上限生效。
- T-12-03 对外发送必须审批。
- T-12-04 低置信不自动行动。
- T-12-05 提醒去重与升级。
- T-12-06 多渠道通知：Web/hzb_qoder/插件按启用状态投递，单渠道失败不影响其他渠道。
- T-12-07 邮箱连接未配置/未开启时不产生事件；配置开启后增量拉取并按外部 id 去重。

## 7. 依赖
[personal-assistant](../personal-assistant.md)、[08-tools](08-tools.md)、[10-events](10-events.md)。
