# mrp-entry 实施方案

依据：`proposal.md`；沿用 `monitor-entry` 的实现（ADR-012）。无 FR/AC 变化。

| # | 任务 | 测试 |
|---|------|------|
| 1 | `compose-files.sh` 用 `add_intranet_site` 加载 MRP 站点 | `scripts/tests/compose-files.test.sh`：未配置不加载、两个域名、缺一项与公网 IP 被拒绝 |
| 2 | `caddy-sites/mrp.caddy`、`compose.mrp.yaml` | `scripts/tests/compose-config.test.sh`；CI 的 `caddy validate` |
| 3 | `deploy.yml` 复制 `compose.mrp.yaml`；`ci.yml` 校验 Caddyfile 时挂载该站点 | `compose-config.test.sh` |
| 4 | `env.example`、部署说明 §2.11.2 | 人工审阅 |
| 5 | TEST：设置 `.env`，部署，验证两个域名 | 写入 `verification.md` |

检查点：任务 5 修改服务器 `.env` 与触发部署须负责人授权。
