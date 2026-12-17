# monitor-entry 验证记录

日期：2026-12-17。分支 `feat/caddy-reverse-proxy`（基于 `develop` `e1611ae`），已快进合并到 `develop`。TEST 已部署 `76d60f3`；生产未启用；未归档。

## 本地

| 检查 | 结果 |
|------|------|
| `bash scripts/tests/compose-files.test.sh` | 70 passed, 0 failed（新增前 50；新增用例先失败 17 条，实现后全部通过） |
| `bash scripts/tests/compose-config.test.sh` | 133 passed, 0 failed（新增前 122；新增用例先失败 10 条） |
| `ci-config`、`workflow-config`、`remote-deploy` 测试 | 17 / 33 / 47 passed, 0 failed |
| `caddy validate`（两个站点同时挂载） | 本机 Docker 未运行，未在本机执行；见 CI |
| shellcheck | 本机未安装，未在本机执行；见 CI |

## CI

- `60a55c8` 的 CI `50025046927` 失败：`scripts` job 的 shellcheck 报告 `compose-config.test.sh` 新增的两条检查 SC2016（单引号中的 `{$MONITOR_*}` 是有意的字面量）。同一次运行中 “Caddyfile is valid with the Archery and Monitor sites” 输出 `Valid configuration`。因 CI 失败，自动部署跳过。
- `76d60f3` 只给这两行加了 `# shellcheck disable=SC2016`（与该文件已有写法相同）。CI `50027399104`：backend、frontend、contract、scripts、stack 全部成功，`test-deploy-gate` 成功，`deploy-test / deploy` 成功（推送 `develop` 后自动部署 `test`）。

## TEST 部署

- 负责人 2026-12-17 授权：CI 通过后在测试服务器加上 MONITOR 配置并部署 `test`。
- 登录：经本机代理（`127.0.0.1:7897`）以 root 密钥登录 `dev-saiflow-01`。部署前确认：`dev-monitor.aibaba.asia` 解析到 `38.60.156.234`；从 `dev-saiflow-01` 访问 `172.16.1.185:18080` 端口开放，HTTP 200。
- `/opt/saiflow/.env`：先备份为 `.env.bak-20261217180511`，再追加 `MONITOR_HOST=dev-monitor.aibaba.asia`、`MONITOR_UPSTREAM=172.16.1.185:18080`；属主 `deploy:deploy`，权限 600。
- 部署由 CI `50027399104` 的 `deploy-test` 完成。部署后：`IMAGE_TAG=76d60f3…-test`；`COMPOSE_FILE=compose.yaml:compose.db-intranet.yaml:compose.archery.yaml:compose.monitor.yaml`；Caddy 容器内 `/etc/caddy/sites-enabled/` 有 `archery.caddy`、`monitor.caddy`，`MONITOR_HOST`、`MONITOR_UPSTREAM` 为上述值；`dev-saiflow-01` 上没有监听 18080。

| 检查 | 证据 | 结果 |
|------|------|------|
| HTTPS 入口 | `https://dev-monitor.aibaba.asia/`：HTTP 200，证书校验通过（`ssl_verify_result=0`），页面标题 `SaiFlow Observe — 独立监控台` | 通过 |
| 原始 Host、`X-Forwarded-Proto: https` | 站点配置中显式 `header_up`（静态测试与 CI `caddy validate` 覆盖）；未在 Monitor 侧抓取请求头 | 配置已验证 |
| 上游端口不对公网开放 | 从本机经公网访问 `38.60.254.45:18080`：无法连接 | 通过 |
| 不影响其他站点 | `https://dev-archery.aibaba.asia/`：302（登录跳转），证书校验通过；部署工作流对三个站点的健康检查成功 | 通过 |

## 限制

- 未在 Monitor 侧确认收到的 `Host` 与 `X-Forwarded-Proto`；Monitor 的日志与配置不在本仓库内。
- 最终审查是作者自查，没有独立审查。

## 生产

不启用：Monitor 尚未在生产部署，`.env` 不设置 `MONITOR_*`。
