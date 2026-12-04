# db-intranet-access 验证记录

日期：2026-12-04。分支 `develop`。TEST（开发/测试环境）部署提交 `f6de4dc3277d378bf09fdbdeb95a25bf6c517056`：它包含本变更的提交，也包含负责人从已废弃的 `chore/ai-workflow-v2` 手动合并到 `develop` 的提交（含迁移 0027、0028）。没有部署生产，没有归档。

## 授权与操作

- 负责人 2026-12-04 授权推送 `develop`、修改 TEST 服务器 `.env`、部署 `test`、在 `dev-saiflow-02` 上验收，并同意服务器操作由 AI 执行。
- 登录方式：本机直连 SSH 11022 超时，改经本机代理连接。负责人把本机公钥加到了两台服务器的 root 账号；`dev-saiflow-02` 的主机密钥指纹 `SHA256:ELmlzIHqxm0IYWn7R+C0D1Q+WolhE3wX9/1Ad1exIxk` 经负责人在服务器上核对一致后才登录。`dev-saiflow-01` 上的 `deploy` 账号（uid 1000）仍然存在，GitHub Deploy 使用的就是它，本次没有改动。
- `dev-saiflow-01` 的 `/opt/saiflow/.env`：先备份为 `.env.bak-20261204031446`，再追加 `DB_BIND_IP=172.16.1.151`、`ARCHERY_HOST=dev-archery.aibaba.asia`、`ARCHERY_UPSTREAM=172.16.1.185:9123`。修改后属主仍为 `deploy:deploy`，权限 600。

## CI

- `908584e` 的 CI `47178915539` 失败，有两处问题：(1) Archery 站点的 Caddy 校验步骤只设置了 `ARCHERY_*`，空的 `{$APP_HOST}` 让第一个站点块被当作全局选项块（`Caddyfile:6: unrecognized global option: handle`）；(2) `scripts/tests/compose-files.test.sh` 被 shellcheck 报告 SC1090/SC2016。两处都只改了 CI 步骤和测试文件，没有改产品代码（`bbd56b0`）。
- `bbd56b0` 的 CI `47179907222`：五个 job 全部成功。
- 部署提交 `f6de4dc` 的 CI `47242968496`：成功。

## 部署

- Actions Deploy `47247901877`（分支 `develop`，目标 `test`）：成功，耗时 4m39s。新的分支检查只允许 `develop`，部署过程中通过了。
- 部署后在 `dev-saiflow-01` 上：
  - `docker ps`：`saiflow-postgres-1 172.16.1.151:5432->5432/tcp`
  - `ss -ltn`：只有 `172.16.1.151:5432` 在监听
  - `.env`：`COMPOSE_FILE=compose.yaml:compose.db-intranet.yaml:compose.archery.yaml`，`IMAGE_TAG=f6de4dc…-test`
- 后端健康：`{"status":"ok","version":"f6de4dc…","database":"ok"}`。

## 验收标准

| AC | 证据 | 结果 |
|---|---|---|
| AC-FR-PLAT-005-01 推送不触发部署 | 推送 `develop`（`908584e`、`bbd56b0`）只触发了 CI；Deploy 唯一的一次运行 `47247901877` 是手动触发（workflow_dispatch） | 通过 |
| AC-FR-PLAT-005-02 拒绝未通过 CI 的提交 | 部署前检查按提交查找 CI 结果，逻辑没有改；`require-deploy-branch` 测试 8/8 通过（`develop` → 允许，`chore/ai-workflow-v2` → 拒绝） | 通过（本次没有触发拒绝路径） |
| AC-FR-PLAT-005-06 数据库不对公网开放 | Deploy 中检查外部数据库端口的步骤成功；从 `dev-saiflow-02` 连接 `38.60.156.234:5432` 被拒绝或超时；端口只发布在内网 IP 上 | 通过 |
| AC-FR-PLAT-005-07 本环境专用内网可以连接数据库 | 从 `dev-saiflow-02`（02 上没有 `nc`，改用 bash `/dev/tcp`，超时 6 秒）连接 `172.16.1.151:5432`：连接建立；同一端口经公网 IP 连接：失败 | 通过 |
| Archery 入口 | `https://dev-archery.aibaba.asia/`：HTTP 200，证书校验通过（`ssl_verify_result=0`），重定向到 `/login/`，页面标题 `Login To Archery` | 通过 |

## 限制

- 最终审查是作者自查，没有独立审查。
- Archery 自身的 CSRF 可信来源设置不在本变更范围内；本次没有验证登录提交。
- 推迟处理的小问题：没有检查 `DB_BIND_IP` 是否确实属于本机网卡；带前导零的 IPv4 能通过校验。这两种情况 Docker 在绑定时都会明确报错。
