# MCP 工具系统

## 1. 目标

将工具提供方从 Agent 内核中解耦。Agent 只依赖统一工具描述和调用结果，不关心工具是内部 HTTP API、数据库、浏览器还是第三方服务。

## 2. 工具命名

```text
mcp:{server_slug}:{tool_name}
```

示例：

```text
mcp:company-knowledge:search
mcp:github:create_issue
mcp:browser:open_page
```

内置适配器使用独立命名空间：

```text
builtin:filesystem:read_file
builtin:sandbox:command
builtin:browser:screenshot
```

Skill 与 Plugin 使用独立命名空间，同样注册进统一 `capabilities` 目录（见 [ADR-0008](adr/0008-capability-four-layers.md)）：

```text
skill:{skill_slug}:{declared_tool}
plugin:{plugin_slug}:{capability}
```

## 3. 组件

```mermaid
flowchart LR
    A[Agent Step] --> R[Tool Resolver]
    R --> P[Policy Engine]
    P --> C[MCP Client Pool]
    C --> S1[MCP Server A]
    C --> S2[MCP Server B]
    P --> B[Builtin Adapters]
    R --> T[(Tool Catalog Cache)]
    P --> AU[(Audit / Invocation DB)]
```

### Tool Resolver

- 将 namespaced name 映射到 server 和 tool。
- 校验输入 JSON Schema。
- 注入租户和 trace 元数据。
- 对超大输出进行摘要和存储。

### Policy Engine

- 基于 principal、tenant、Agent profile 和 execution 做 allow/deny。
- 风险分级：low、medium、high、critical。
- 高风险工具要求 approval。
- Shell、写文件、发消息、删除、支付等操作默认拒绝或需审批。

### MCP Client Pool

- 每个 server 维护有界客户端池。
- 支持 streamable HTTP；本地 stdio 仅允许受控 sideload 容器。
- 健康检查、重连、超时和熔断。
- 不在 workflow 中缓存连接对象；连接生命周期由 gateway 管理。

### Tool Catalog Cache

- 缓存 `list_tools()` 结果及 schema hash。
- TTL 默认 5 分钟，可手动刷新。
- Server 能力变化通过版本号使旧缓存失效。

### Worker 与 Gateway 的调用协议

Gateway 是独立进程，持有连接池、凭证和 Policy 执行；工具调用由 Worker 的 `mcp_step` 发起，两者通过内部 RPC 通信（gRPC 或内网 HTTP + mTLS，不暴露到 edge 网络）：

| 接口 | 作用 |
|---|---|
| `POST /internal/v1/invocations` | 入参 `invocation_id`、`tool_call_id`、`namespaced_name`、`arguments`、`tenant_id`、`execution_id`、`trace_context`；返回统一结果。`invocation_id` 即幂等键 |
| `GET /internal/v1/catalog` | 按 `agent_profile_id` 返回授权能力子集与 `content_hash` |
| `POST /internal/v1/resources/read` | 读取 resource，返回对象存储引用 |

约束：Policy Engine 只在 Gateway 侧做一次完整判定，API 侧仅做入口校验；`tool_invocations` 与审计由 Gateway 写入，Worker 不重复写；Worker 不缓存连接对象。

### 工具描述变更（防投毒）

`list_tools()` 的 `content_hash`（schema + description + annotations）与上次目录不一致时，该工具自动 `enabled=false` 并生成审核待办；人工确认后才恢复可用。避免 server 静默改写描述向模型注入指令。

## 4. 工具发现

1. 注册 server。
2. Gateway 建立连接并调用 `list_tools()`。
3. 校验 server identity、tool schema 和 annotations，并比对 `content_hash`（变化时按"工具描述变更"处理）。
4. 持久化 `mcp_tools` 目录。
5. 按 Agent profile 生成可用工具子集。
6. Planner/Agent 只看到被授权的工具。

MCP 工具目录不是权限来源。即使工具出现在目录中，调用时仍要重新鉴权。

### 4.1 Resources 与 Prompts

首期执行入口仍是 tools，但 Gateway 同时发现并治理另外两类能力：

- **Resources**：作为只读上下文来源。通过 `list_resources` / `read_resource` 能力发现和读取，应用租户权限、URI allowlist、大小限制和敏感信息脱敏。读取结果通过 durable step 进入工作区或上下文引用，不直接注入系统指令。
- **Prompts**：作为版本化模板。通过 `list_prompts` / `get_prompt` 能力获取，保存 server、名称、参数 schema 和内容 hash。Agent 只能选择授权模板，模板中的变量在调用前校验。

resources 和 prompts 的目录缓存、健康检查和审计与 tools 共用基础设施，但使用独立操作类型和幂等键。读取 resource 或渲染 prompt 不得绕过工具权限策略。

## 5. 调用契约

内部统一结果：

```json
{
  "ok": true,
  "content": [
    {
      "type": "text",
      "text": "..."
    }
  ],
  "structuredContent": {},
  "isError": false,
  "meta": {
    "server": "company-knowledge",
    "tool": "search",
    "durationMs": 42
  }
}
```

错误：

```json
{
  "ok": false,
  "error": {
    "code": "MCP_TIMEOUT",
    "message": "Tool invocation timed out",
    "retryable": true
  }
}
```

映射规则：

- MCP `is_error=true` 视为工具失败，不是传输失败。
- 超时、连接断开、限流按 retryable 分类。
- schema 不匹配直接失败，不盲目重试。
- 输出超过大小限制时存对象存储，返回引用和摘要。

## 6. 调用生命周期

1. Agent 产生 tool call，生成稳定 `tool_call_id`。
2. 创建 `tool_invocation`，状态 RUNNING。
3. 检查权限、风险、配额和幂等记录。
4. 高风险工具创建 approval 并进入 durable wait。
5. 调用 MCP `call_tool()`。
6. 校验并标准化结果。
7. 在事务中记录结果、审计和幂等状态。
8. 写 `tool_call_end` 事件。
9. 将 observation 返回 Agent workflow。

## 7. 超时与重试

| 错误 | 默认策略 |
|---|---|
| 连接失败 | 最多 3 次指数退避 |
| 429 | 遵守 Retry-After，最多 3 次 |
| 5xx | 最多 2 次，带 jitter |
| 超时 | 按工具风险决定是否重试 |
| 鉴权失败 | 不重试 |
| 参数错误 | 不重试 |
| 结果未知的写操作 | 查询幂等状态，否则 NEEDS_ATTENTION |

所有 retry 共用同一个业务幂等键。

## 8. 并发与隔离

- 按 server 设置最大并发和每租户并发。
- 慢工具使用独立队列，例如 `tool-heavy`。
- 一个 server 故障不应阻塞其他 server。
- 每次调用有独立 timeout 和取消上下文。
- stdio server 使用独立子进程，禁止访问宿主工作区。

## 9. 安全

- endpoint 必须通过 SSRF 校验，禁止云元数据地址和未授权内网。
- 凭证存 secret reference，运行时注入，不存工具目录。
- TLS 校验开启。
- 对工具返回内容做提示注入标记，不自动提升为系统指令。
- 工具输出在进入 LLM 前进行大小限制和敏感信息脱敏。
- 高风险工具参数写入脱敏审计。

## 10. 内置工具边界

旧项目的 51 个内置工具不应全部直接迁移。保留：

- 文本/文件读写，限制在工作区。
- 受控命令执行，必须容器沙箱。
- 浏览器工具，独立 profile 和网络策略。
- 图像/音频理解适配器。
- 审计与路径安全检查。

邮件、IM、云资源等优先通过 MCP 或内部 API 接入。

## 11. 验收

- 动态新增 server 后无需修改 Agent 代码即可发现工具。
- server 重启后 client pool 自动恢复。
- 工具超时不会导致工作流历史损坏。
- 高风险工具未经审批无法执行。
- 同一 tool_call_id 重试不产生重复业务效果（在工具支持幂等时）。
- 完整调用链可通过 trace ID 查询。

## 12. 参考

- MCP Python SDK Client：https://py.sdk.modelcontextprotocol.io/zh/client/
- MCP Client 开发文档：https://modelcontextprotocol.io/docs/develop/build-client
