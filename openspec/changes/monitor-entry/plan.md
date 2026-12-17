# monitor-entry 实施方案

依据：`proposal.md`；沿用 `db-intranet-access` 的 Archery 入口实现（ADR-012）。无 FR/AC 变化。

| # | 任务 | 测试 |
|---|------|------|
| 1 | `compose-files.sh`：抽出 `add_intranet_site PREFIX FILE EXAMPLE`，Archery 与 Monitor 共用（同时设置或同时留空；上游为内网 IPv4:端口） | `scripts/tests/compose-files.test.sh`：Monitor 未配置不加载、配置后加载、引号、缺一项、公网 IP、无端口、端口 0/65536、带 `http://` 均拒绝且错误信息含 `MONITOR_`；`COMPOSE_FILE` 含全部覆盖文件；原 Archery 用例不变 |
| 2 | `caddy-sites/monitor.caddy`：`{$MONITOR_HOST}` → `reverse_proxy {$MONITOR_UPSTREAM}`，显式 `header_up Host {host}`、`header_up X-Forwarded-Proto https` | `scripts/tests/compose-config.test.sh` 静态检查；CI 的 `caddy validate` |
| 3 | `compose.monitor.yaml`：向 Caddy 传两个变量并挂载站点，不发布端口 | `compose-config.test.sh` |
| 4 | `deploy.yml` 复制 `compose.monitor.yaml`；`ci.yml` 校验 Caddyfile 时挂载 Archery 与 Monitor 两个站点 | `compose-config.test.sh`、`ci-config` / `workflow-config` 测试 |
| 5 | `env.example`、ADR-008、Architecture、部署说明 §2.11.1 | 人工审阅 |
| 6 | TEST：设置 `.env`，部署，验证 `https://dev-monitor.aibaba.asia` | 写入 `verification.md` |

检查点：任务 6 修改服务器 `.env` 与触发部署须负责人授权。
