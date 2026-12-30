# Proposal

## Why

MRP（仓库 `aibaba-go/mrp-monorepo`）的测试环境与 SaiFlow 共用 `dev-saiflow-01`（负责人 2026-12-28 决定）。这台服务器的 80、443 端口由 SaiFlow 的 Caddy 使用，MRP 需要经它以 HTTPS 域名对外访问。

## What Changes

- Caddy 增加可选的 MRP 站点，与 Monitor 入口（`monitor-entry`）采用同一模式：`caddy-sites/mrp.caddy` 由 `compose.mrp.yaml` 挂载，只有 `.env` 同时设置 `MRP_HOST` 与 `MRP_UPSTREAM` 时才加载，上游必须是内网 IPv4:端口。
- 测试环境：`dev-mrp-app.aibaba.asia`、`dev-mrp-admin.aibaba.asia` → `172.16.1.151:18090`。生产环境不设置，不受影响。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

无（不改变任何 FR 或 AC；基础设施变更，以 `--skip-specs` 归档）。

## Impact

- 应用代码、接口、数据模型不变。公网开放端口不变。
- 加载站点时会重建 Caddy，测试环境所有站点中断几秒。
- MRP 停止时只有它的两个域名受影响；SaiFlow 的 Caddy 停止时 MRP 也无法访问。

## 非目标（Non-goals）

- 不部署、不配置 MRP 本身。
- 不用于生产环境。

## Open questions

无。
