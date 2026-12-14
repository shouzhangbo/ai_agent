# Ops

- `prometheus.yml`：抓取 `api:8000/metrics`（Prometheus 文本格式）。
- `grafana-dashboard.json`：Executions / Outbox / Devices 三个面板，导入 Grafana 即可。
- 指标：`agent_executions_total`、`agent_outbox_unpublished`、`agent_devices_online`。

后续可扩展：按 tenant 维度、workflow 恢复次数、工具错误率。
