# 测试与验收

## 1. 测试原则

持久化系统的核心风险不是普通单元测试能覆盖的。必须验证：

- 进程在任意 step 边界崩溃后的行为。
- 外部副作用结果未知时的处理。
- 多 Worker、多 Scheduler 和重复消息下的幂等。
- 事件重放和实时订阅切换的一致性。
- 租户隔离和高风险工具策略。

## 2. 测试金字塔

### 2.1 单元测试

- 状态机转换。
- DAG 就绪计算和拓扑排序。
- 幂等键和请求 hash。
- 事件 payload schema。
- MCP 结果标准化。
- 路径解析、SSRF、脱敏和限额。

### 2.2 集成测试

使用真实 PostgreSQL 和 Redis：

- Alembic migration。
- repository 事务和 RLS。
- outbox relay。
- SSE 重放。
- DBOS workflow/step 注册和恢复。
- MCP mock server。

### 2.3 故障注入

在测试环境通过进程 kill、网络断连、数据库重启和超时模拟验证：

- Worker kill -9。
- API kill -9。
- Postgres 连接中断。
- Redis 清空。
- MCP 超时和 5xx。
- LLM 限流。
- 对象存储部分失败。

### 2.4 端到端验收

使用真实 LLM 和至少一个真实 MCP Server，覆盖完整用户路径。

## 3. 持久化测试场景

### T-1 已完成 step 不重跑

1. 创建带 4 个 step 的测试工作流。
2. 每个 step 增加调用计数。
3. 在第 3 个 step 前 kill Worker。
4. 重启并等待完成。
5. step 1、2 调用计数为 1，step 3 按幂等策略执行，step 4 执行。

### T-2 外部成功但结果未入库

1. Mock 工具返回成功后立即终止 Worker。
2. 不写入幂等结果。
3. 重启后系统查询 provider request ID。
4. 能查询则恢复结果；不能查询则进入 RESULT_UNKNOWN，不盲目重试。

### T-3 持久化等待

1. 工作流等待用户输入 3 天。
2. 停止 Worker 24 小时。
3. 重启后仍等待。
4. 输入后继续，不重新执行等待前步骤。

### T-4 Durable sleep

1. 工作流 sleep 60 秒。
2. 期间多次重启 Worker。
3. 只在到期后继续，不缩短等待。

### T-5 暂停与恢复

1. 执行到工具循环。
2. 请求 pause。
3. 当前 step 完成或超时后进入 PAUSED。
4. resume 后从下一 step 继续。

### T-6 取消传播

1. 启动 8 个子任务。
2. 父取消。
3. 所有子任务最终 CANCELLED 或 SUCCEEDED。
4. 不产生新的工具调用。

### T-7 版本隔离与滚动升级

1. 用 v1 创建一个长运行执行并完成前两个 step。
2. 部署 v2 Worker（注册 `*-v2` 队列），确认 v1 执行不被 v2 恢复或继续执行。
3. 新执行落到 v2 队列。
4. v1 队列归零后摘除 v1 注册，确认无 pending/running 遗留。

## 4. 调度测试

- cron 时区正确。
- 暂停状态跨 Scheduler 重启保持。
- 两个 Scheduler 同时触发只创建一个 occurrence。
- 重复 trigger 幂等。
- 补跑窗口和最大次数生效。
- Scheduler 崩溃后 DBOS schedule 可恢复。

## 5. 事件测试

- seq 连续且唯一。
- 状态变化与事件同事务。
- `Last-Event-ID` 精确重放。
- 重放与 Redis 订阅切换无漏洞。
- Redis 清空后功能不中断。
- 慢客户端被断开但不影响 Worker。
- 终态后无额外业务事件。

## 6. 多 Agent 测试

- DAG 依赖正确。
- 并发上限在多 Worker 下成立。
- 子任务恢复不重复启动。
- 失败策略符合计划。
- 父取消传播完整。
- 子 Agent 工具权限隔离。
- 汇总只读取已授权结果。

## 7. MCP 测试

- tools 动态发现和 schema 缓存失效。
- 多 server 隔离。
- 超时、重试、熔断。
- `is_error` 正确映射。
- 大输出转存对象存储。
- 高风险工具审批。
- endpoint SSRF 防护。
- 工具 description/annotation 变化时自动禁用并进入审核，不静默生效。
- Skill 加载 step 固化 `(skill_id, version, content_hash)`，重放不读取最新版本；未授权 skill 不出现在目录中。
- Plugin 安装校验签名与 `requires` 声明，越权声明或 hook 绕过策略均被拒绝并写审计。

## 8. 安全测试

- 跨租户访问 execution、artifact、schedule、MCP。
- IDOR 和批量枚举。
- 路径穿越、符号链接和文件类型绕过。
- Shell/浏览器逃逸。
- Webhook 重放。
- JWT audience/expiry/issuer。
- 密钥和 PII 日志扫描。
- 依赖和镜像漏洞。

## 9. 性能测试

- API 创建/查询 P95。
- Worker 队列吞吐和恢复时间。
- 10k 事件执行的重放延迟。
- 100 个并发执行下的 Postgres 锁和连接池。
- MCP 高延迟下的 Worker 资源占用。
- SSE 慢客户端对 API 的影响。

## 10. 验收门槛

上线前必须满足：

- AC-1 至 AC-5 全部通过。
- 所有故障注入场景有明确结果，无静默数据丢失。
- 无跨租户访问漏洞。
- 备份恢复演练成功。
- 核心流程 trace 完整。
- 调度、MCP、SSE 和 Worker 告警可用。
- 高风险工具默认拒绝或审批。

## 11. 测试数据与隔离

- 每个测试使用独立 tenant 和 workspace。
- MCP、LLM 使用 mock 或测试密钥。
- 不在测试环境使用生产凭证。
- 测试完成后按 tenant 清理数据。
- 故障注入测试记录完整时间线，便于复现。
