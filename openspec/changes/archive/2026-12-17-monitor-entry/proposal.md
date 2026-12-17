# Proposal

## Why

自研的 Monitor 应用监控服务部署在本环境专用内网中的服务器上（开发/测试环境为 `dev-saiflow-02`，`172.16.1.185:18080`），需要像 Archery 一样经 Caddy 以 HTTPS 域名对外访问。

## What Changes

- Caddy 增加可选的 Monitor 站点，与 Archery 入口（ADR-012）采用同一模式：站点文件 `scripts/deploy/caddy-sites/monitor.caddy`，由 `compose.monitor.yaml` 挂载；只有服务器 `.env` 同时设置 `MONITOR_HOST` 与 `MONITOR_UPSTREAM` 时才加载，上游必须是内网 IPv4:端口，否则部署在改动任何服务之前停止。
- 转发要求：对外启用 HTTPS（Caddy 自动申请证书）；转发时保留原始 `Host`；向上游发送 `X-Forwarded-Proto: https`。
- 开发/测试环境：`dev-monitor.aibaba.asia` → `172.16.1.185:18080`。
- 生产环境：域名 `monitor.aibaba.asia` 已配置，Monitor 尚未部署；`.env` 暂不设置，不生成站点，Monitor 部署后再填写上游（负责人 2026-12-17 确认）。
- `compose-files.sh` 把 Archery 的校验抽成可复用的函数，Archery 与 Monitor 共用同一规则；CI 的 Caddyfile 校验同时挂载两个站点；部署复制 `compose.monitor.yaml`。
- 文档：ADR-008（入口一行）、`docs/30-design/Architecture.md`（Caddy 一行）、`docs/deployment/README.md` §2.11.1、`scripts/deploy/env.example`。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

无（不改变任何 FR 或 AC；基础设施变更，以 `--skip-specs` 归档）。

## Impact

- 暴露面：Monitor 经 HTTPS 对公网开放，不限制来源 IP，访问控制依赖 Monitor 自身的登录（负责人 2026-12-17 确认，与 Archery 相同）。公网开放端口仍只有 80/443 与 SSH 11022；Monitor 的端口不对公网开放。
- 应用代码、接口、数据模型不变。

## 非目标（Non-goals）

- 不部署、不配置 Monitor 本身（含其外部地址、Cookie 与来源校验设置），也不定义其权限策略。
- 不在 Caddy 上增加 Basic Auth 或来源 IP 限制。
- 不为生产环境启用该站点，直到 Monitor 在生产部署。

## Open questions

无。
