# RFC-16 本地工具执行器

## 1. 范围与职责
workspace/browser/coding/terminal/artifact/skill。复用现有 `readOnly`/`requireApproval`/预览/指纹实现。

## 2. 接口签名
```ts
type ToolSpec = {
  id: string
  readOnly: boolean
  requireApproval: boolean
  jsonSchema: unknown
  invoke(args: unknown, ctx: ToolContext): Promise<ToolResult>
}
```

## 3. 数据表（本地）
工作区文件；`outbox`；审计 JSONL（不含正文/凭据）。

## 4. 状态机
`pending → approval → running → done | denied | error | cancelled`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 路径逃逸 | `resolve + relative_to(root)`，拒符号链接 |
| 敏感文件 | 拒绝读取 |
| Skill 无沙箱 | 默认不开放；明示风险 |
| 超时/崩溃 | deadline + 可中断 |

## 6. 测试点
- T-16-01 路径穿越/绝对路径/符号链接拒绝。
- T-16-02 写操作未审批拒绝。
- T-16-03 删除进 `.agent-trash`。
- T-16-04 审批指纹漂移拒绝。
- T-16-05 Skill 脚本未声明 `script-exec` 拒绝。

## 7. 依赖
[local-connector](../local-connector.md)、[security](../security.md)。
