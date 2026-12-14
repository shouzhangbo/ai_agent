# RFC-11 上下文与记忆

## 1. 范围与职责
token 预算、历史裁剪/压缩、画像、承诺、语义召回（可选）。引用优先，原文不跨边界。

## 2. 接口签名
```python
def build_context(state, budget: Budget) -> Prompt      # system + history + tools
def compact(history, target_tokens) -> CompactResult
def get_profile(tenant_id, principal_id) -> Profile      # 只读
def remember(item, actor) -> MemoryItem                  # actor 必须是用户
def forget(item_id, actor) -> None                       # tombstone
```

## 3. 数据表
`context_snapshots`、`memory_shares`、`assistant_preferences`、`assistant_commitments`。

## 4. 状态机
- Memory item：`active → deleted(tombstone)`
- Snapshot：`created → referenced → expired`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 爆窗 | 预算 + 丢序 history→memory→skill |
| 记忆污染 | 模型只读，写权归人 |
| 跨租户泄露 | tenant 谓词 + 授权 |
| 删除不生效 | tombstone 传播 |

## 6. 测试点
- T-11-01 超预算丢序可审计。
- T-11-02 模型不能自写长期记忆。
- T-11-03 删除后不可回忆且 tombstone 传播。
- T-11-04 历史只传摘要+引用，不传原文。

## 7. 依赖
[cloud-local-runtime](../cloud-local-runtime.md)、[protocol](../protocol.md)。
