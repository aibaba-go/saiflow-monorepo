# db-intranet-access 实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让数据库只在本机 Docker 内部网络和本环境专用内网上可以连接；在 TEST 的 Caddy 上增加 Archery 入口 `dev-archery.aibaba.asia`。

**Architecture:** 不改 `compose.yaml` 的默认行为：服务器 `.env` 没有配置时，数据库不发布端口，也没有 Archery 站点；CI 和生产保持现状。新增两个 Compose 覆盖文件，`.env` 中有对应变量时才加载：`compose.db-intranet.yaml` 把 5432 只发布在 `DB_BIND_IP` 上；`compose.archery.yaml` 把 Archery 站点片段挂进 Caddy。`compose-files.sh` 负责读取 `.env`、校验地址必须是私有 IPv4，并输出 compose 参数；部署结束后由它核对数据库实际发布的地址。

**Tech Stack:** Bash、Docker Compose、Caddy 2、GitHub Actions；测试使用 `scripts/tests/lib.sh` 的 `check`，以及 `scripts/tests/fakes/docker`。

**Spec:** `openspec/changes/db-intranet-access/specs/platform-baseline/spec.md`（FR-PLAT-005、AC-FR-PLAT-005-06/07）；`proposal.md`。

## Global Constraints

- 系统数据库 SHALL NOT 从公网访问；SHALL 只接受来自本机 Docker 内部网络和本环境专用内网的连接（ADR-012）。
- 公网只开放 80/443 和 SSH 11022。各服务器的内网 IP、Archery 的域名和内网地址只写在服务器 `.env` 中，不进仓库。
- TEST 环境的值：`DB_BIND_IP=172.16.1.151`，`ARCHERY_HOST=dev-archery.aibaba.asia`，`ARCHERY_UPSTREAM=172.16.1.185:9123`。
- 只部署 TEST（`dev-saiflow-01`）；生产不部署。部署脚本遵循现有写法：`set -euo pipefail`，shellcheck 通过，可执行位由 `executable-bits.test.sh` 检查。
- 文档改动遵循 AI-WORKFLOW §4：`docs/` 只写当前结构与决策，部署记录写入 `verification.md`。

## Review Focus

1. `DB_BIND_IP` 写成 `0.0.0.0`、公网 IP、IPv6 或带空格、引号：部署应在任何服务改动之前失败，不能把 5432 发布到公网。→ Task 1 的 `compose-files.test.sh`。
2. 只用 `compose.yaml` 手动执行 `docker compose up`：数据库端口会被收回，变回“不发布”，属于安全方向的退化。部署 README 要写明，用 `compose-files.sh` 生成参数。→ Task 3。
3. 只配了 `ARCHERY_HOST`、没配 `ARCHERY_UPSTREAM`（或反过来），或者上游地址是公网地址：部署失败，Caddy 不会转发到公网。→ Task 2 的测试。
4. 没有配置 Archery 的环境（CI、生产）：Caddy 的空 glob import 只会产生警告，三个站点照常启动。→ Task 2 由 CI stack 实际验证。
5. 部署后实际发布的地址和 `.env` 不一致（例如残留的旧容器）：部署失败并报出实际地址。→ Task 1 的发布核对测试。

---

### Task 1：数据库只发布在内网 IP 上（AC-FR-PLAT-005-06、-07）

**Files:**
- Create：`scripts/deploy/compose.db-intranet.yaml`、`scripts/deploy/compose-files.sh`、`scripts/tests/compose-files.test.sh`
- Modify：`scripts/deploy/remote-deploy.sh`、`scripts/tests/remote-deploy.test.sh`、`scripts/tests/fakes/docker`（`port` 分支，按 `FAKE_DB_PORT` 返回）、`scripts/tests/compose-config.test.sh`、`.github/workflows/deploy.yml`（复制新文件）、`scripts/deploy/env.example`（`DB_BIND_IP=`，注释说明只填本机内网 IP）

**Interfaces:**
- Produces：`compose-files.sh` 被 `source` 后提供：
  - `env_value KEY`：按 `db-roles.sh` 的 M5 方式读取 `$DEPLOY_DIR/.env`（去掉引号，取最后一行）。
  - `is_private_ipv4 ADDR`：返回 0 或 1，只接受 10/8、172.16/12、192.168/16。
  - `compose_args`：把 compose 参数写入数组 `COMPOSE_ARGS`，校验失败时返回非 0 并输出原因。
  - `check_db_published`：对 postgres 容器执行 `docker port <cid> 5432`。`DB_BIND_IP` 为空时要求输出为空；否则要求每一行都等于 `$DB_BIND_IP:5432`。不一致时返回非 0，并输出实际地址。

- [ ] **Step 1：写失败的测试** `compose-files.test.sh`，覆盖以下情形：
  - `DB_BIND_IP` 未设置：参数只含 `compose.yaml`。
  - `DB_BIND_IP=172.16.1.151`：参数含 `compose.db-intranet.yaml`。
  - `0.0.0.0`、`38.60.156.234`、`::`、`172.32.0.1`、空串加空格这几种值：`compose_args` 失败。
  - `check_db_published`：fake 返回 `172.16.1.151:5432` 时通过；返回 `0.0.0.0:5432`，或者 `DB_BIND_IP` 为空但 fake 有输出时，失败。
- [ ] **Step 2：** 运行 `bash scripts/tests/compose-files.test.sh`，预期 FAIL（脚本还不存在）。
- [ ] **Step 3：实现** `compose.db-intranet.yaml`，只包含一项：`services.postgres.ports: ["${DB_BIND_IP:?}:5432:5432"]`。再实现 `compose-files.sh` 的上述函数。
- [ ] **Step 4：修改 `remote-deploy.sh`。**
  - 在 `db-roles.sh --check` 之后、登录 GHCR 之前，执行 `compose_args`，失败即退出；用 `COMPOSE_ARGS` 替换原来的 `compose=(...)`。
  - 在 `up -d --remove-orphans` 之后执行 `check_db_published`。
  - 在 `remote-deploy.test.sh` 中补充：设置了 `DB_BIND_IP` 时，`pull` 和 `up` 的调用都带上覆盖文件；值不合法时，第一个 docker 调用之前就以非 0 退出。
- [ ] **Step 5：修改 `compose-config.test.sh`。**
  - 原有的 "postgres publishes no ports" 检查保留，它针对的是 `compose.yaml`。
  - 新增两项检查：覆盖文件中只有 `${DB_BIND_IP:?}:5432:5432` 一个映射；`deploy.yml` 复制了 `compose.db-intranet.yaml` 和 `compose-files.sh`。
- [ ] **Step 6：** 依次运行 `bash scripts/tests/compose-files.test.sh`、`remote-deploy.test.sh`、`compose-config.test.sh`、`executable-bits.test.sh`、`workflow-config.test.sh` 以及 `shellcheck scripts/deploy/*.sh`，预期全部通过。
- [ ] **Step 7：提交** `[db-intranet-access] publish PostgreSQL only on the environment's intranet IP (FR-PLAT-005)`

### Task 2：TEST 的 Caddy 增加 Archery 入口

**Files:**
- Create：`scripts/deploy/caddy-sites/archery.caddy`、`scripts/deploy/compose.archery.yaml`
- Modify：`scripts/deploy/Caddyfile`（文件末尾加 `import /etc/caddy/sites-enabled/*.caddy`）、`scripts/deploy/compose-files.sh`、`scripts/tests/compose-files.test.sh`、`scripts/tests/compose-config.test.sh`、`.github/workflows/deploy.yml`（复制 `caddy-sites/` 和覆盖文件）、`.github/workflows/ci.yml`（stack 任务）、`scripts/deploy/env.example`

**Interfaces:**
- Consumes：Task 1 的 `env_value`、`is_private_ipv4`、`compose_args`。
- Produces：`compose_args` 新增规则：`ARCHERY_HOST` 和 `ARCHERY_UPSTREAM` 要么都为空，要么都有值；`ARCHERY_UPSTREAM` 必须是 `私有IPv4:端口`，端口为 1–65535。两者都有值时，追加 `-f compose.archery.yaml`。

- [ ] **Step 1：写失败的测试。**
  - 两个变量都为空：不加载 Archery 覆盖文件。
  - `dev-archery.aibaba.asia` + `172.16.1.185:9123`：加载。
  - 只配其中一个、上游为 `38.60.254.45:9123`、上游为 `172.16.1.185`（缺端口）：都失败。
- [ ] **Step 2：** 运行测试，预期 FAIL。
- [ ] **Step 3：实现三个文件。**
  - `archery.caddy`：`{$ARCHERY_HOST} { reverse_proxy {$ARCHERY_UPSTREAM} }`。
  - `compose.archery.yaml`：给 caddy 注入 `ARCHERY_HOST: ${ARCHERY_HOST:?}` 和 `ARCHERY_UPSTREAM: ${ARCHERY_UPSTREAM:?}`，并挂载 `./caddy-sites/archery.caddy:/etc/caddy/sites-enabled/archery.caddy:ro`。
  - 扩展 `compose_args`，加入上述规则。
- [ ] **Step 4：在 CI stack 任务的 Caddy 健康检查之后新增一步。** 用 `docker run --rm caddy:2 caddy validate` 校验带 Archery 片段的 Caddyfile，环境变量为 `ARCHERY_HOST=archery.localhost` 和 `ARCHERY_UPSTREAM=10.0.0.1:9123`。原有的三站健康检查本身就验证了“没有片段时 Caddy 照常启动”。
- [ ] **Step 5：** 运行 Task 1 Step 6 的全部命令，加上 `bash scripts/tests/smoke-check.test.sh`，预期全部通过。
- [ ] **Step 6：提交** `[db-intranet-access] add optional Archery entry to Caddy for environments that configure it`

### Task 3：规范与架构文档

**Files:**
- Create：`docs/30-design/adr/ADR-012-intranet-database-access.md`，内容包括背景、决策、取舍（超级用户连接 Archery、Archery 登录页对公网开放、不加 `DOCKER-USER` 防火墙规则的理由）和版本历史。
- Modify：
  - `docs/30-design/adr/ADR-008-vps-docker-hosting.md`：服务器、入口、数据库三行，暴露面一节，版本 1.3.0。
  - `docs/00-standards/Python-Backend-Structure.md` §3 第 1 条，以及版本历史。
  - `docs/30-design/Architecture.md` §5：服务器、数据两行，以及版本历史。
  - `docs/deployment/README.md`：§31；§213 增加部署后的发布核对；新增一节“内网访问与 Archery”，说明 `.env` 的三个变量、Archery 连接参数（主机为本机内网 IP、端口 5432、`POSTGRES_USER`），以及必须用 `compose-files.sh` 生成 compose 参数。
  - `AGENTS.md`：规则 7 加上已确认的例外，版本 3.4.0。

- [ ] **Step 1：** 按 proposal 和上一轮确认的措辞写入以上文件。
- [ ] **Step 2：** 运行 `grep -rn "只在 Docker 内部网络可达" docs AGENTS.md`，预期没有输出；再运行 `git diff --check`，预期通过。
- [ ] **Step 3：提交** `[db-intranet-access] record intranet-only database access and the Archery entry (ADR-012)`

### Task 4：发布分支改为 `develop`（AC-FR-PLAT-005-01、-02）

**Files:**
- Modify：`scripts/require-deploy-branch.sh`（`ALLOWED_REF="refs/heads/develop"`）、`scripts/tests/require-deploy-branch.test.sh`、`.github/workflows/ci.yml`（`on.push.branches: [develop]`，首行注释）、`.github/workflows/deploy.yml`（步骤名）、`docs/deployment/README.md` §3、`docs/30-design/adr/ADR-006-ai-native-workflow.md`（发布分支一节加注，版本 1.2.11）

- [ ] **Step 1：改测试。** `refs/heads/develop` → 0；`refs/heads/chore/ai-workflow-v2` → 1；`refs/tags/develop` → 1；`refs/heads/develop-old` → 1；其余原有用例保留。
- [ ] **Step 2：** 运行 `bash scripts/tests/require-deploy-branch.test.sh`，预期 FAIL。
- [ ] **Step 3：** 修改脚本、两个工作流和文档。
- [ ] **Step 4：** 运行 `require-deploy-branch`、`workflow-config`、`compose-config` 测试，再运行 `git grep -n 'chore/ai-workflow-v2' -- .github scripts docs/deployment`，预期测试通过、grep 没有输出。
- [ ] **Step 5：提交** `[db-intranet-access] deploy from develop instead of the retired chore/ai-workflow-v2 (FR-PLAT-005)`

### Task 5：TEST 发布与验收（需要负责人授权）

- [x] **Step 1：** 推送 `develop` 后等待 CI 全部通过。
- [x] **Step 2：** 经负责人授权，在 `dev-saiflow-01` 的 `/opt/saiflow/.env` 中写入 Global Constraints 里的三个值，保持文件权限 600。
- [x] **Step 3：** 用 Actions Deploy（分支 `develop`）部署到 `test`，预期成功，且“database port is closed from outside”这一步通过（AC-06）。
- [x] **Step 4：** 从 `dev-saiflow-02` 运行 `nc -z -w 5 172.16.1.151 5432`，预期成功（AC-07）。打开 `https://dev-archery.aibaba.asia`，预期返回 Archery 登录页，HTTPS 证书有效。
- [x] **Step 5：** 把结果写入 `openspec/changes/db-intranet-access/verification.md`（AC → 证据 → 结果），然后提交。

## 需要负责人确认的检查点

1. **不加 `DOCKER-USER` 防火墙规则（与上一轮的建议不同）。** 数据库端口只绑定在内网 IP 上，从公网 IP 已经连不上；内网又是你独享的 VLAN，防火墙规则原本防的是共享内网里的其他客户，现在不存在。另外，这条规则需要 root 权限，重启后要另外持久化，部署账号也查不到它的状态。取舍会写进 ADR-012。如果你仍然要加，我再补一个 Task。
2. **用覆盖文件实现，而不是直接改 `compose.yaml`。** 这样没有配置的环境（CI、生产）行为完全不变。代价是手动运维时必须用 `compose-files.sh` 生成参数。
3. Task 4 Step 2 需要修改 TEST 服务器的 `.env`，Step 4 需要登录 `dev-saiflow-02`：由我执行，还是由你执行？
