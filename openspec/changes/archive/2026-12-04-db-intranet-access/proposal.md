# Proposal

## Why

现在每个环境有多台 VPS，数据库管理工具 Archery 装在同一环境里的另一台服务器上（开发/测试环境为 `dev-saiflow-02`）。现行规则是数据库只在 Docker 内部网络里可以访问（ADR-008、STD-005 §3），所以 Archery 无法连接。本变更把规则改为：数据库只接受本机 Docker 内部网络和本环境专用内网（VLAN）的连接，公网仍然不能访问。

## What Changes

- 修改 FR-PLAT-005：数据库仍然 SHALL NOT 从公网访问，另外 SHALL 只接受本机 Docker 内部网络和本环境专用内网的连接。
- 发布分支由已废弃的 `chore/ai-workflow-v2` 改为 `develop`（负责人 2026-12-04 确认）：推送到 `develop` 和所有 PR 运行 CI；Deploy 只接受 `develop` 上 CI 已通过的提交，仍由人手动触发、手动选择 `test` / `production`。功能分支或 worktree 分支合并到 `develop`。AC-FR-PLAT-005-01 的推送分支相应改为 `develop`。
- 新增 AC-FR-PLAT-005-07：从本环境内网中的另一台服务器可以连接数据库；同一端口从公网不能连接。AC-FR-PLAT-005-06 保持不变。
- 新增 `ADR-012`（数据库仅限内网访问），修订 ADR-008（服务器、数据库两行以及暴露面一节）。服务器表补上 `dev-saiflow-01`、`dev-saiflow-02` 的公网 IP 和内网 IP；文档中这套环境写作"开发/测试环境"，部署目标仍叫 `test`；生产环境写"尚未部署，部署时用相同策略"。
- `AGENTS.md` 规则 7 增加一个例外：数据库管理员口令可以配置到本环境的数据库管理工具（Archery）中。该工具只部署在本环境专用内网内的服务器上，权限与审计由工具内部的策略控制。
- 开发/测试环境的 Caddy 增加 Archery 的访问入口：域名 `dev-archery.aibaba.asia`（DNS 已配置并生效，指向 `dev-saiflow-01` 的公网 IP 38.60.156.234），由 Caddy 自动申请 HTTPS 证书，经专用内网转发到 `dev-saiflow-02` 上的 Archery。没有配置该入口的环境（例如生产）不生成这个站点。ADR-008 的"入口"一行相应修订为：Caddy 也可以把请求转发到本环境专用内网中的服务。
- 一并修订 `docs/00-standards/Python-Backend-Structure.md` §3 第 1 条、`docs/30-design/Architecture.md` §5 和 `docs/deployment/README.md` 的相关描述。
- 实施（写在 `plan.md` 中）：数据库端口只发布在本机内网 IP 上；限制来源为本环境内网网段；部署检查增加"数据库只在内网 IP 上监听"；增加可选的 Archery 站点配置；只部署开发/测试环境。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `platform-baseline`：修改 FR-PLAT-005 中数据库可访问范围的语句与 AC-FR-PLAT-005-01 的推送分支，新增一条验收标准。

## Impact

- 部署：Compose 中数据库的端口发布方式、服务器上的来源限制、Caddy 站点配置，以及部署工作流的端口检查都要改。各服务器的内网 IP、Archery 的域名和内网地址放在服务器的环境变量文件里，不进仓库。
- 暴露面：Archery 的登录页通过 HTTPS 对公网开放，访问控制依赖 Archery 自身的登录与策略。公网开放的端口仍然只有 80/443 和 SSH 11022。
- 应用代码、接口、数据模型都不变。
- 安全取舍：Archery 使用数据库管理员账号（超级用户）连接。这样做的风险是 Archery 一旦被攻破，数据库会完全失控；管理员口令也要在两处维护（环境变量文件和 Archery）。负责人已接受这个取舍（2026-12-04），由 ADR-012 记录。

## 非目标（Non-goals）

- 不部署、不配置 Archery 本身（包括它在 `dev-saiflow-02` 上的监听地址和反向代理需要的可信来源设置），也不定义 Archery 内部的权限策略。本变更只负责 Caddy 上的入口。
- 不为 Archery 新建数据库账号，不修改现有的业务、迁移、报表和同步账号。
- 不改动生产环境（尚未部署）；以后部署生产时采用相同策略。
- 不开放公网访问数据库，也不改变 SSH 隧道这种访问方式。
- 不修改 PDPA 与操作审计相关的要求（负责人确认这次无需考虑）。
- 不做自动部署，不建 `release` 分支。负责人 2026-12-04 决定拆到后续 change（暂名 `branch-deploy-flow`）：推送到 `develop` 且 CI 通过后自动部署到测试环境，测试仍可手动重新部署；推送到 `release` 只运行 CI，生产仍手动触发且只接受 `release` 上 CI 已通过的提交；`release` 在本变更 TEST 验收通过后从 `develop` 创建。
- 不处理废弃分支上尚未进入 `develop` 的其他提交（例如 `sync-rule-delete`），由其作者合并到 `develop`。

## Open questions

无。负责人 2026-12-04 已确认：
- Archery 在开发/测试环境的内网地址为 `172.16.1.185:9123`，Caddy 转发到这个地址。
- Archery 入口对公网开放，不限制来源 IP，访问控制依赖 Archery 自身的登录与策略。
- 内网是独享的 VLAN；生产与测试分属不同服务商，物理上不相通；Archery 每个环境各部署一套，使用 PostgreSQL 管理员口令连接。
