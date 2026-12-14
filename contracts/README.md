# 契约源码（Contracts）

> 人类可读协议见 [docs/protocol.md](../docs/protocol.md)。本目录是**机器可校验**的事实来源。

## 目录

```text
contracts/
  protocol/
    envelope.schema.json       # 消息信封
    payloads.v1.schema.json    # 各消息 payload（$defs）
    task-package.schema.json   # 交接包
  fixtures/                    # 黄金消息样本
  codegen/ts/protocol.d.ts     # 给 hzb_qoder 的 TS 类型
```

## 版本

- `protocolVersion`：`MAJOR.MINOR`，连接时协商。
- schema 文件名带主版本（`payloads.v1`），破坏性变更升 `v2`。
- `schemaVersion` 用于单条消息/包内部演进。

## 使用

- 云端 Python 模型：[backend/app/protocol/models.py](../backend/app/protocol/models.py)
- 本地 TypeScript 类型：`codegen/ts/protocol.d.ts`
- 一致性测试：`backend/tests/test_protocol_contract.py`（校验 fixtures 同时通过 JSON Schema 与 Python 模型）

## 代码生成

```bash
make codegen
```

生成 `contracts/codegen/py/payloads_generated.py` 与 `contracts/codegen/ts/payloads.generated.d.ts`。
`backend/tests/test_codegen.py` 校验生成文件与 schema 一致（漂移即失败）。

## 变更流程

1. 改 [docs/protocol.md](../docs/protocol.md)。
2. 改本目录 schema。
3. 更新 fixtures 与两端类型。
4. 跑一致性测试；破坏性变更需升 MAJOR。
