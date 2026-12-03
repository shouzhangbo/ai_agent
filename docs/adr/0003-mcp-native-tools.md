# ADR-0003: 工具系统采用 MCP-first

## Status

Accepted

## Context

旧项目将 51 个内置工具集中在大型 router 中，工具 schema、权限、执行和业务耦合。新平台要求工具可动态接入、跨项目复用，并支持多 Agent 独立权限。

## Decision

以 MCP 作为主要工具协议：

- MCP Server 提供 tools、resources 和 prompts。
- Gateway 负责发现、连接池、健康、权限和审计。
- Agent 只看到授权工具目录。
- 文件、Shell、浏览器等能力通过内置适配器提供，但遵守相同 policy interface。
- 所有调用统一为 durable step。

## Consequences

### Positive

- 工具提供方与 Agent 内核解耦。
- 可动态发现和更新工具。
- 多语言工具生态可复用。
- 权限、超时、审计可以集中实现。

### Negative

- MCP 生态仍在演进，需要处理版本和 schema 差异。
- 每个 server 增加连接和运维成本。
- 工具自身幂等能力不一致。
- 提示注入风险随外部工具增加。

### Neutral

- 旧工具需要逐个迁移或封装。
- 内置工具不会全部保留。

## Alternatives Considered

### 继续使用单体 Tool Router

实现快，但耦合强、难扩展、难做租户权限和动态发现。

### 自定义 JSON-RPC 工具协议

可控但重复建设 MCP 已有能力。

### 仅内置工具

无法满足“工具全来自 MCP server”的产品方向。

## References

- https://modelcontextprotocol.io/docs/develop/build-client
- https://py.sdk.modelcontextprotocol.io/zh/client/
