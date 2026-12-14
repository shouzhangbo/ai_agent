# RFC-08 工具系统（MCP / Skill / Builtin）

## 1. 范围与职责
MCP Gateway（连接池/策略/审计）、Skill Registry（解析/注入/脚本）、Builtin 适配器。

## 2. 接口签名
```python
def register_server(spec) -> Server
def list_tools(tenant_id, profile_id) -> list[Tool]
def call_tool(namespaced_name, args, ctx) -> ToolResult
def fingerprint(server_id, tool) -> str

def load_skill(skill_id) -> SkillManifest
def render_skill(skill, budget_chars) -> str
def run_skill_script(skill_id, script_id, args) -> ScriptResult
```

## 3. 数据表
`mcp_servers`、`mcp_tools`（含 fingerprint）、`tool_invocations`、`skills`（新增）。

## 4. 状态机
- Server：`registering → healthy → degraded → down`
- Tool：`enabled ↔ disabled`（fingerprint 变更触发重确认）
- Skill：`draft → enabled → disabled`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 工具投毒 | 描述 `<untrusted_tool>` 包装 + 指纹复审 |
| schema 漂移 | `TOOL_FINGERPRINT_CHANGED` |
| 大输出 | 转存 + 摘要 |
| SSRF | endpoint 校验 + 内网禁用 |

## 6. 测试点
- T-08-01 描述/schema 变更后需重新确认。
- T-08-02 SSRF/元数据地址被拒。
- T-08-03 超时/is_error 正确映射。
- T-08-04 Skill 超预算整块跳过并审计。
- T-08-05 Skill 脚本需 `script-exec` + 审批。

## 7. 依赖
[mcp-tools](../mcp-tools.md)、[protocol](../protocol.md)、[personal-assistant](../personal-assistant.md)。
