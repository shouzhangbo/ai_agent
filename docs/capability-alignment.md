# 云端与 hzb_qoder 能力对齐方案（MCP / Skill / Plugin）

> 状态：方案设计稿（2026-12-16）。本文只定义目标架构、契约与分期，不含代码实现。
> 范围：ai_agent（云端）与 hzb_qoder（本地）之间 MCP、Skill、插件的模型统一、执行面打通与资产同步。

## 1. 现状与问题

| 维度 | ai_agent 云端 | hzb_qoder 本地 | 问题 |
|---|---|---|---|
| Skill | `SKILL.md`（frontmatter 仅 `name/description/permissions/scripts`）、版本/hash、启停、上下文注入、容器脚本沙箱 | 同源 `SKILL.md` 约定，脚本额外支持 `argv`，启用绑定内容/脚本哈希 | 约定基本同源但两套解析器与注册表，无同步；云端不识别 `argv` |
| MCP | 注册/发现/健康/指纹漂移/风险映射/执行路由/stdio+HTTP | `@modelcontextprotocol/sdk`，stdio/SSE/HTTP，工具指纹与审批 | 各自维护 server 列表，无共享 |
| Plugin | **无实现**，仅设计文档提及 | 完整框架（plugin-sdk/cli、manifest v1–v3、catalog/installer/runtime-manager/SSRF 防护/飞书桥） | 能力只存在本地一方 |
| 执行协同 | Device Gateway + `local_tool_call`，协议 v1.0 | Connector 仅暴露 `system.info`、`echo`、`workspace.list/read` | 本地 Skill/MCP/插件未暴露给云端 |
| 资产同步 | `contracts/` 仅 envelope / tool_call / handoff 等 | 无云端同步客户端 | 无同步协议、无能力摘要、无漂移处理 |

结论：格式层面 Skill/MCP 接近可互认，但运行时缺少"暴露 + 同步"两条链路，插件未对齐。

## 2. 目标与原则

1. **统一能力描述，不合并运行时**：云端负责租户级注册表、策略、配额、审计；hzb_qoder 负责本地执行与用户授权。
2. **一份契约、两端解析**：Skill / MCP / Plugin 使用同一 canonical schema，同一份 fixture 两端解析结果必须一致。
3. **云端管期望态，本地管安装与授权**：云端下发 desired state（启用/禁用/版本锁定）；本地敏感能力的安装、启用、执行仍需本地确认。
4. **执行位置跟随注册位置**：云端 Skill 走云端沙箱，hzb 能力走本地 Connector，不在另一端"代跑"。
5. **安全前置**：内容哈希/工具指纹绑定；权限声明与执行分离；写操作审批；私网地址拦截；密钥只存引用。

## 3. 统一能力模型

新增 `contracts/capability/`：

| Schema | 关键字段 | 收敛方式 |
|---|---|---|
| `skill-manifest.schema.json` | `name`、`description`、`permissions`（`script-exec/workspace-read/workspace-write/network`）、`scripts[{id,path,argv}]`、`body`、`contentHash` | 以 hzb 解析器为准；云端补 `argv` 解析与校验，统一长度/数量/文件大小上限 |
| `mcp-server.schema.json` | `id`、`name`、`transport(http/stdio)`、`endpoint` 或 `command`、`authRef`、`allowlist`、发现工具列表及 `fingerprint` | 由现有云端 `McpServer/McpTool` 与 hzb `McpConfigStore` 字段求交集抽出 |
| `plugin-manifest.schema.json` | `schemaVersion/id/name/version/publisher/description`、`capabilities{skills,mcpServers,api,cli}`、`configSchema`、`artifactSha256` | 取 hzb plugin-sdk v2/v3 manifest 的云端子集；云端首期只存清单与展开后的能力 |
| `capability-digest.schema.json` | 能力条目列表：`kind(id/skill/mcp_tool/plugin)`、`id`、`version`、`contentHash`/`fingerprint`、`enabled` | 用于 `register` 与同步时的漂移比对和增量计算 |

统一规则：

- **哈希漂移即失效**：Skill 内容或任一脚本、MCP 工具集或 server 版本、插件 artifact 任一变化 → 哈希不匹配 → 置 `pending_approval`，不继承旧批准。
- **能力展开**：插件是 bundle，聚合产物为 Skill 列表 + MCP Server 列表 + API 工具描述；云端与 Connector 使用同一展开规则。
- **命名空间**：跨端引用统一 `kind` + 局部 id；对外工具名按第 4 节规则生成。

## 4. 执行面打通

### 4.1 本地能力暴露

hzb Connector 在 `register.payload.tools` 中按已启用能力上报命名空间工具，并带 `readOnly`、`requireApproval`、`fingerprint`、`sourceType`、`capabilityRef`：

| 工具名 | 来源 | 默认风险 |
|---|---|---|
| `skill__{skillId}__{scriptId}` | 本地已启用 Skill 脚本 | 写，需审批（本地无 OS 沙箱，需明示） |
| `mcp__{serverId}__{toolName}` | 本地 MCP Server 发现工具 | 按 MCP annotations 推导 |
| `plugin__{pluginId}__{toolId}` | 本地插件 API / 任务工具 | 按 `readOnly`/`sensitive` |

- 本地已启用 Skill 的正文不逐条上报，只报元数据与摘要；调用脚本时才走工具。
- 回调协议 continuation：`tool_call.payload` 增加 `capabilityRef`（兼容旧字段），`tool_result` 保持现状。

### 4.2 云端接入

- `DeviceTool` 增加 `source_type`（`local_tool/skill/mcp/plugin`）与 `capability_ref`。
- Policy Engine、`_authorize_tool`、审批、投影、审计、配额全部复用现有链路，不新增旁路。
- 审批桥补全：
  - 云端审批通过 → 下发 `approval_granted`（带 `requestId`、`tool`、`inputHash`、过期时间）。
  - hzb 本地校验哈希与用户确认（设置页/弹窗）→ 回传 `approval_result`（`accepted/denied`）。
  - 云端收到 accepted 才发送 `tool_call`；denied 直接落 `ToolInvocation=DENIED`。
  - 未实现本地确认前，保持默认拒绝而不是自动放行。
- 工具指纹变化在 `register` 时由云端比对，标记 drift 并停用，需重新审批。

## 5. 资产同步协议 v1.1

采用 **REST 目录 + WS 摘要通知**，不通过 WS 传大包。

### 5.1 上报（本地 → 云端）

`POST /v1/devices/{deviceId}/capabilities`

```json
{
  "deviceId": "hzb-qoder",
  "digestVersion": 1,
  "capabilities": [
    {"kind": "skill", "id": "weekly-report", "version": 3, "contentHash": "sha256:...", "enabled": true},
    {"kind": "mcp_server", "id": "local-fs", "transport": "stdio", "enabled": true,
     "tools": [{"name": "read_file", "fingerprint": "sha256:..."}]},
    {"kind": "plugin", "id": "dingtalk", "version": "1.2.0", "artifactSha256": "sha256:...", "enabled": false}
  ]
}
```

- `register` 时可只携带摘要（`capabilityDigest`），完整描述按需通过上面接口上报。
- 区分 `installed` 与 `enabled`：本地已安装未启用不能视为云端可用。

### 5.2 下发（云端 → 本地）

- 云端新增 `GET /v1/capability-catalog?since=<cursor>`：返回租户发布的 Skill/MCP/Plugin 清单、版本、哈希、下载引用（对象存储预签名或小包 base64）与 `desired` 状态。
- `register_ack.payload` 增加 `desired`（同一结构子集：`kind/id/version/hash/enabled`）与 `catalogCursor`。
- 本地应用策略：
  - 只读/已批准且哈希一致 → 可直接切换启用状态。
  - 新资产或哈希变化 → 落本地待确认列表，用户在设置页确认后才生效。
  - 同名不同哈希 → 标记 `drift`，保留本地版本，不自动覆盖。
- 卸载采用 tombstone，保留审计与调用记录。
- 云端新增表：`plugins`、`capability_bindings`（tenant/device/kind/capability_id/version/hash/enabled/updated_at）。
- 新增 API：`POST/GET /v1/plugins`、`GET/POST /v1/capability-catalog`、`GET/POST /v1/devices/{id}/capabilities`（具体路径在实现期冻结）。

### 5.3 增量与断线

- 以 `capability-digest` + `catalogCursor` 做增量同步，重连不重复安装。
- 同步操作写审计：`capability.register/sync/approve/enable/disable/drift/purge`，两端 traceId 贯通。

## 6. 插件对齐策略

- **首期**：云端实现插件登记与清单校验（复用 hzb manifest 规则的子集校验）、能力展开（skills + mcpServers + api 工具描述）与绑定管理；安装目录、运行时、管理 UI 仍在 hzb。云端调用插件能力经 Connector。
- **二期（可选）**：云端无头场景需要插件 API 能力时，按 `capabilities.api` 在云端沙箱执行，复用 SSRF 防护、超时与响应大小限制。
- **不做**：云端插件市场分发/签名体系、未经本地同意自动安装。

## 7. 安全与鉴权补齐

| 项 | 方案 |
|---|---|
| 设备鉴权 | 替换 `dev:<tenant>:<device>` 开发令牌：设备 token + 轮换，或 mTLS/JWT；`parse_device_token` 保留为开发模式 |
| 密钥 | 云端只存 `authRef`/`auth_secret_ref`；本地存系统密钥链（沿用 `cloud_connector.token` 模式） |
| SSRF / 私网 | 两端共用同一套拦截规则：拒绝回环/私网/链路本地地址，禁止跨域重定向 |
| 权限 | `permissions` 仅声明；执行前校验（云端容器沙箱 / 本地审批预览明示无 OS 沙箱风险） |
| 租户隔离 | 能力表按 `tenant_id` 隔离；设备绑定校验沿用 Gateway 的 execution tenant/host_device 校验 |
| 工具指纹漂移 | 注册/同步/调用前比对，漂移即停用并重新审批 |

## 8. 分期与验收

| 阶段 | 内容 | 主要产物 | 验收 |
|---|---|---|---|
| P0 契约对齐 | canonical schema、两端解析器对齐、fixture 交叉测试、codegen | `contracts/capability/*`、Python/TS 对照测试 | 同一 `SKILL.md`/manifest fixture 两端解析结果一致；`argv`/未知字段/超限/权限非法边界一致 |
| P1 执行面 | Connector 暴露命名空间工具、摘要与指纹、DeviceTool 扩展、本地审批回执 | hzb `apps/mastra-server/src/connector/tools.ts` 等、云端 `device/gateway.py` / `services/policy.py` / 审批桥 | 云端设备工具列表可见全部命名空间工具；只读工具调用成功；写工具审批且本地拒绝正确回传；指纹漂移停用 |
| P2 资产同步 | 能力表、上报/目录接口、desired 状态、drift 检测、设置页同步状态 | 云端 API/迁移、hzb 同步客户端与设置页 | 下发/启用/漂移/断线续传/租户隔离测试通过 |
| P3 插件与联调 | 云端插件登记与能力展开、真实双端联调 | 文档更新、e2e 脚本 | 不依赖 Docker 的本地 WS 冒烟通过；镜像源解除后补真实栈 e2e |

## 9. 明确不做

- 不合并两套 Skill/MCP 注册表为同一运行时。
- 不把云端注册表变成强制远程安装源。
- 首期不做云端插件运行时与插件签名分发。
- 不改变现有 Cloud Skill 容器沙箱、hzb 本地脚本执行位置。

## 10. 待确认决策

1. 同步的权威顺序：默认云端 desired state 只能切换"已安装且哈希一致"的资产，新增资产必须本地确认；是否允许管理员强制安装？
2. 本地审批回执的交互形态：桌面弹窗优先，Web GUI/CLI 是否同时支持命令行确认？
3. 插件清单版本基线：仅支持 hzb v2/v3，还是兼容 v1 平铺字段？

## 11. 关联文档

- `docs/protocol.md`、`contracts/`
- `docs/local-connector.md`、`docs/joint-development.md`
- `docs/progress.md`（P2-13、P2-14、P1-7/P1-8）
- hzb_qoder：`docs/cloud-connector.md`、`packages/plugin-sdk`、`packages/agent-core/src/skills/manifest.ts`
