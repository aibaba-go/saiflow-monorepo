---
doc_id: ADR-012
title: "ADR-012 — 数据库仅限内网访问与 Archery 入口"
type: adr
status: accepted
version: 1.0.0
updated: 2026-12-04
owner: Product Engineering
related: [ADR-008, ADR-011, FR-PLAT-005, NFR-SEC-003]
doc_source: manual
---

# ADR-012 — 数据库仅限内网访问与 Archery 入口

## 状态

accepted（2026-12-04，负责人确认；变更 `db-intranet-access`）。修订 ADR-008 中"数据库只在 Docker 内部网络可达"的决定。

## 上下文

- 每个环境现在有多台 VPS。每台服务器都有一个公网 IP 和一个内网 IP；同一环境的服务器之间通过该环境独享的 VLAN 互连。生产与开发/测试分属不同的服务商，物理上不相通。
- 数据库管理工具 Archery 部署在同一环境的另一台服务器上（开发/测试环境为 `dev-saiflow-02`），需要连接本环境的数据库。ADR-008 规定数据库只在 Docker 内部网络可达，Archery 因此无法连接。
- 负责人确认：内网是独享的 VLAN；不需要为此考虑 PDPA 与操作审计；Archery 的权限与审计由 Archery 内部的策略控制。

## 决策

- **可访问范围：** 数据库只接受来自本机 Docker 内部网络和本环境专用内网的连接，不接受公网连接（FR-PLAT-005）。
- **实现方式：** 数据库端口只发布在本机内网 IP 上（服务器 `.env` 的 `DB_BIND_IP`），不发布在公网 IP 或 0.0.0.0 上。部署前校验 `DB_BIND_IP` 必须是私有 IPv4，部署后核对实际发布的地址。没有配置 `DB_BIND_IP` 的环境保持原状，不发布数据库端口。
- **Archery 账号：** Archery 使用 PostgreSQL 管理员账号（`.env` 的 `POSTGRES_USER`）连接。这是 `AGENTS.md` 规则 7 的一个例外：管理员口令可以配置到本环境的 Archery 中，由 Archery 负责保管。其他外部服务各用一个专用的最小权限账号。
- **Archery 入口：** 开发/测试环境的 Caddy 提供 `dev-archery.aibaba.asia`（DNS 指向 `dev-saiflow-01`），自动申请 HTTPS 证书，经内网转发到 `172.16.1.185:9123`。入口对公网开放，不限制来源 IP，访问控制依赖 Archery 自身的登录。入口地址只写在服务器 `.env`（`ARCHERY_HOST`、`ARCHERY_UPSTREAM`）中；上游必须是内网 IPv4 加端口。
- **各环境：** 开发/测试环境按本 ADR 部署。生产环境目前还没有部署内网访问和 Archery，以后部署时采用相同策略。

## 取舍

- **超级用户连接 Archery：** 一旦 Archery 被攻破，攻击者可以完全控制数据库，包括通过 `COPY ... PROGRAM` 在数据库容器里执行命令。管理员口令也要同时在两处维护：服务器的 `.env` 和 Archery。负责人接受这个风险；如果以后要收紧，可以给 Archery 建一个能读写全部数据但不是超级用户的专用账号。
- **Archery 登录页对公网开放：** 数据库操作的风险集中在 Archery 的账号上，Archery 账号应使用强口令。
- **不加主机防火墙（`DOCKER-USER`）规则：** 数据库端口只绑定在内网 IP 上，从公网 IP 已经连不上；VLAN 是独享的，内网里没有其他客户。防火墙规则需要 root 权限，重启后还要另外持久化，部署账号也查不到它的状态，所以收益小、维护成本高。以后如果内网不再独享，需要重新评估。
- **用 Compose 覆盖文件实现：** 没有配置的环境（CI、生产）行为完全不变。代价是手动运维时，必须用 `compose-files.sh` 生成 compose 参数；只用 `compose.yaml` 执行 `up` 会收回数据库端口，这属于安全方向的退化。

## 链接

- [ADR-008 运行环境](ADR-008-vps-docker-hosting.md)
- [代理规则 7](../../../AGENTS.md#7-ai-代理硬规则)
- [部署说明：内网访问与 Archery](../../deployment/README.md)

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 1.0.0 | 2026-12-04 | Product Engineering | 初版：数据库只接受本机 Docker 内部网络与本环境专用内网的连接；Archery 用管理员账号连接；开发/测试环境 Caddy 增加 Archery 入口 |
