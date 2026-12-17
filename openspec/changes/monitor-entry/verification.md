# monitor-entry 验证记录

日期：2026-12-17。分支 `feat/caddy-reverse-proxy`（基于 `develop` `e1611ae`）。尚未合并、未部署、未归档。

## 本地

| 检查 | 结果 |
|------|------|
| `bash scripts/tests/compose-files.test.sh` | 70 passed, 0 failed（新增前 50；新增用例先失败 17 条，实现后全部通过） |
| `bash scripts/tests/compose-config.test.sh` | 133 passed, 0 failed（新增前 122；新增用例先失败 10 条） |
| `ci-config`、`workflow-config`、`remote-deploy` 测试 | 17 / 33 / 47 passed, 0 failed |
| `caddy validate`（两个站点同时挂载） | 未在本机执行：本机 Docker 未运行；由 CI 步骤 “Caddyfile is valid with the Archery and Monitor sites” 执行 |
| shellcheck | 未在本机执行（未安装）；由 CI 执行 |

## CI

待推送后记录。

## TEST 部署

待负责人授权后记录：`dev-saiflow-01` 的 `/opt/saiflow/.env` 追加 `MONITOR_HOST=dev-monitor.aibaba.asia`、`MONITOR_UPSTREAM=172.16.1.185:18080`，运行 Deploy（`test`），验证 `https://dev-monitor.aibaba.asia` 证书有效、返回 Monitor 页面，上游收到原始 Host 与 `X-Forwarded-Proto: https`。

## 生产

不启用：Monitor 尚未在生产部署，`.env` 不设置 `MONITOR_*`。
