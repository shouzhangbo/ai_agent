# ADR-0008: 能力模型采用 Tool / MCP / Skill / Plugin 四层

## Status

Accepted

## Context

原方案的工具系统只覆盖两层：MCP 协议与工具（`mcp:` / `builtin:` 命名空间）、网关与策略。核对整套文档后确认 **skill 与 plugin 零提及**：没有目录表、没有加载时机、没有版本固化、没有授权与签名模型。一旦引入这两类能力，`mcp_tools`、`tool_invocations`、`GET /v1/tools` 都要改，越晚补代价越高。

四类能力解决的是不同问题：工具回答"能做什么"，skill 回答"怎么做"，plugin 回答"怎么分发与安装"。

## Decision

1. **四层模型**：
   - Tool：原子能力，一次调用对应一个 durable step，已有 JSON Schema 与统一结果契约。
   - MCP：工具与上下文（tools / resources / prompts）的协议层，由 Gateway 发现、连接与治理。
   - Skill：版本化指令包（指令 + 资源 + 声明依赖工具 + 参数 schema），影响上下文装配，不提供网络能力。
   - Plugin：分发与安装单元（skills + MCP server 声明 + CLI + hooks + `requires` 权限声明 + 签名），不是新的执行原语。
2. **统一能力目录**：新增 `capabilities` 表（`source ∈ {mcp, builtin, skill, plugin}`），`mcp_tools` 收敛为其 `source='mcp'` 的扩展。授权走 `agent_profile_capabilities`（精确 ID 或 pattern，deny 优先）。
3. **Skill 加载是 step**：加载动作封装为 durable step，执行固化 `(skill_id, version, content_hash)`，重放不读最新版本；内容进入模型上下文，按不可信文本处理并计入 token 预算。
4. **Plugin 不绕过策略**：安装/升级是控制面操作，校验签名与 `requires` 声明、记录审计、外部 provider 权限需审批；其声明的工具与 skill 只作为目录与授权上限的输入，hooks 同样受 Policy Engine、审计和幂等账本约束。
5. **命名空间**：`skill:{skill_slug}:{declared_tool}`、`plugin:{plugin_slug}:{capability}`，与 `mcp:`、`builtin:` 并列。
6. **与 MCP prompts / resources 的边界**：MCP prompts 是 server 自带的模板，MCP resources 是只读上下文来源，二者仍由 Gateway 治理；Skill 是平台侧的指令包，二者不重复登记，Skill 可引用 resource 但不替代它。

## Consequences

### Positive

- 接 skill / plugin 无需重构工具主链路，目录、授权、审计、幂等复用同一套。
- Skill 的版本固化让重放确定性与 prompt/工具版本 pin 落在同一条规则上。
- Plugin 作为纯组合层，不增加运行时概念。

### Negative

- 新增三张目录/版本表与一套管理接口（`/v1/capabilities`、`/v1/skills`、`/v1/plugins`），控制面面积变大。
- Skill 内容进入上下文带来新的提示注入面，需持续的审核与来源标记。

### Neutral

- 旧的内置工具迁移时，同时写入 `capabilities`（`source=builtin`）。

## Alternatives Considered

### Skill 只是 MCP Prompt

把指令包挂在 server 的 prompts 上即可复用现有发现链路，但 prompt 无资源文件、无依赖工具声明、无安装与签名语义，且绑定 server；平台无法独立治理。

### Skill 定义为 Tool

可复用调用链，但 skill 不产生外部副作用，模型需要的是"上下文里的作业指导"而非"一次调用"，硬塞会导致每轮无关加载与预算失真。

### Plugin 作为独立服务

带来服务发现与跨服务鉴权成本，与 ADR-0006 的模块化单体方向冲突；Plugin 本质是安装与分发元数据。

## References

- 数据结构见 [数据模型 §3.17–3.21](../data-model.md)
- 命名空间与 Gateway 协议见 [MCP 工具系统](../mcp-tools.md)
- 接口见 [API 契约 §6.4](../api-contract.md)
