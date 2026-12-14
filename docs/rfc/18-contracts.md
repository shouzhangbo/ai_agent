# RFC-18 契约与联合开发

## 1. 范围与职责
JSON Schema、codegen（ts/py）、fixtures、conformance、兼容矩阵。

## 2. 接口签名
```bash
make schema        # 校验 schema
make codegen       # 生成 ts/py
make conformance   # 双端一致性
make matrix        # 云端 N x 本地 N-1
```

## 3. 目录
```text
contracts/
  protocol/*.schema.json
  codegen/ts|py
  fixtures/
  conformance/
```

## 4. 状态机
Schema：`draft → review → frozen → deprecated`

## 5. 失败模式与对策
| 失败 | 对策 |
|---|---|
| 两端漂移 | CI 生成检查 + conformance |
| 破坏性变更 | schema diff 拦截 |
| 版本碎片 | 兼容 N-1 + 能力协商 |

## 6. 测试点
- T-18-01 codegen 与 schema 同步。
- T-18-02 破坏性变更被 CI 拦截。
- T-18-03 跨版本矩阵通过。
- T-18-04 黄金 fixtures 双端可解析。

## 7. 依赖
[protocol](../protocol.md)、[joint-development](../joint-development.md)。
