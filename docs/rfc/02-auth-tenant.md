# RFC-02 认证与租户

## 1. 范围与职责
OIDC/JWT、API Key、租户上下文注入、设备令牌校验。所有请求的租户只来自认证，不信任请求体。

## 2. 接口签名
```python
def authenticate(token: str) -> Principal  # {tenant_id, principal_id, roles}
def require_scope(p: Principal, scope: str) -> None
def verify_device_token(token: str) -> DevicePrincipal  # {tenant_id, device_id}
```

## 3. 数据表
`tenants`、`principals`、`devices`（token_hash, status）。

## 4. 状态机
- Principal：`active ↔ suspended`
- Device：`registering → online → draining → offline | revoked`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 跨租户 IDOR | repository 强制 tenant 谓词 + 复合键 |
| Token 过期/错误 audience | 401，拒绝 |
| 设备吊销 | 断连 + `DEVICE_REVOKED` |
| 请求体伪造 tenant | 忽略，以 token 为准 |

## 6. 测试点
- T-02-01 跨租户读取 execution/artifact/schedule 全部 404。
- T-02-02 过期/错误 audience/issuer 拒绝。
- T-02-03 吊销设备重连被拒。
- T-02-04 API Key 仅限绑定 scope。

## 7. 依赖
[security](../security.md)、[data-model](../data-model.md)。
