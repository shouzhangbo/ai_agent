# 安全设计

## 1. 安全目标

- 租户之间严格隔离执行、工作区、产物、工具和调度。
- Agent 不能获得超出其 profile 的工具权限。
- Shell、浏览器、文件写入等高危能力默认受限。
- 密钥不进入数据库、事件、日志或模型上下文。
- 所有控制操作和高风险工具调用可审计。
- 单区域自托管不意味着可以绕过内网安全边界。

## 2. 身份与授权

### 2.1 认证

- 用户：OIDC/JWT access token。
- 服务：API key 或工作负载身份，绑定 tenant 和 scope。
- Webhook：HMAC 签名 + timestamp + nonce。
- MCP Server：独立凭证，按 server 和 tenant 隔离。

### 2.2 授权

角色建议：

| 角色 | 权限 |
|---|---|
| viewer | 查看执行、事件和产物 |
| member | 创建执行、工作区和调度 |
| admin | 管理 MCP、成员和租户策略 |
| operator | 恢复、取消、调试工具和查看系统指标 |
| service | 指定 scope 的 API 调用 |

每次资源访问都同时校验 tenant 和 resource ownership。404 与 403 的选择需避免泄露跨租户资源存在性。

## 3. 租户隔离

- 数据库所有业务表包含 tenant_id。
- API 从认证 claim 注入 tenant，禁止请求体指定。
- Worker 在每个数据库事务中设置租户上下文。
- MySQL 8.0 不支持行级安全（RLS），租户隔离由应用层强制：repository 统一注入 `tenant_id` 谓词 + 复合键 + 静态检查 + 跨租户 IDOR 测试，不依赖数据库层兜底。
- 对象存储 key 包含不可猜测的 tenant/workspace/execution 前缀。
- MCP client pool 按 tenant 隔离凭证和连接。
- Redis Stream key 和消费组包含 tenant/execution 边界。

## 4. 执行沙箱

### 4.1 Worker 信任边界

Durable Worker 本身是可信服务，但工具执行必须隔离：

- Worker 容器以非 root 运行。
- 只读根文件系统，临时目录使用独立卷。
- 不挂载宿主 Docker socket、SSH key 或云凭证。
- 网络默认拒绝，只放行 LLM、MCP、对象存储和必要 DNS。
- CPU、内存、进程数、磁盘和运行时间限制。
- seccomp/AppArmor 基线。

### 4.2 Shell

- 禁止直接使用 `asyncio.create_subprocess_shell` 在 Worker 中执行任意命令。
- 每次命令在独立沙箱容器执行。
- 只挂载 execution workspace。
- 命令参数使用 argv 数组，避免 shell 拼接。
- 高风险命令需要 approval。
- 首期若不提供 gVisor/Firecracker，则明确声明 Docker 隔离不是不可信多租户的完整安全边界。

### 4.3 浏览器

- 独立容器和 browser profile。
- 不访问宿主用户目录和真实浏览器会话。
- 阻止访问内网、云元数据和文件 URL。
- 下载文件写入独立临时区并扫描。
- CDP 端口不对宿主暴露。

### 4.4 文件

- 复用旧项目的 `resolve + relative_to(root)` 路径校验模式。
- 同时防御符号链接逃逸。
- 文件大小、数量、类型和路径深度受限。
- 上传文件扫描 malware 和危险类型。
- 下载通过 artifact ID，不接收任意路径。

## 5. 工具安全

- 工具按 low/medium/high/critical 分级。
- 默认只允许只读、低风险工具。
- 写操作、外发消息、删除、支付、权限变更必须审批或禁止。
- 工具 schema 在调用前校验，禁止动态构造未验证参数。
- MCP endpoint 做 SSRF 校验和 DNS rebinding 防护。
- 工具返回值视为不可信内容，不自动解释为系统指令。
- 输出进入 LLM 前限制大小并脱敏。

## 6. 提示注入防御

提示注入不能被单一过滤器彻底解决，采用多层缓解：

1. 将用户输入、工具输出和系统指令分离。
2. 工具输出加边界标记和来源元数据。
3. Agent 不能根据工具内容自行扩大权限。
4. 高风险操作由独立 policy engine 决策，不依赖 LLM 自述。
5. 对疑似注入内容记录安全事件并降低工具权限。
6. 重要外部动作要求人工确认或签名 Webhook。

## 7. 密钥管理

- 首期使用部署平台 secret 或加密环境变量注入。
- 数据库只保存 `secret://...` 引用。
- 日志和审计对 `api_key`、`token`、`password`、`authorization`、`cookie`、`secret` 等字段脱敏。
- LLM 和 MCP 请求不记录完整 headers。
- 定期轮换，支持立即吊销。
- 禁止将 `.env` 和真实凭证提交到文档或仓库。

## 8. 数据保护

- 外部流量 TLS。
- 数据库和对象存储静态加密。
- 备份加密并限制访问。
- PII 和敏感文档默认不进入长期 trace。
- 事件和日志设置保留期。
- 支持按租户导出和删除。

## 9. 限流与滥用防护

- principal、tenant、IP 多维限流。
- 每租户并发执行、MCP QPS、token 预算和存储配额。
- SSE 连接数和带宽限制。
- 对重复失败、工具风暴和异常外发设置熔断。
- 外部 Webhook 验签、防重放和去重。

## 10. 审计

记录：

- 认证和授权失败。
- 执行创建、暂停、恢复、取消、重试。
- 工作区和产物访问。
- MCP server 和工具配置变更。
- 高风险工具调用。
- 密钥引用变更（不记录明文）。
- 运维恢复和 fork 操作。

审计日志追加写，普通应用角色不可修改。

## 11. 安全验证

上线前必须完成：

- 跨租户 IDOR 测试。
- 路径穿越和符号链接测试。
- SSRF 测试。
- Shell 和浏览器逃逸测试。
- 提示注入回归集。
- 密钥泄露扫描。
- 依赖漏洞和容器镜像扫描。
- 备份恢复演练。

## 12. 风险接受

单区域自托管意味着宿主机或区域故障仍会造成停机。必须通过备份和恢复流程降低数据丢失，不宣称跨区域高可用。
