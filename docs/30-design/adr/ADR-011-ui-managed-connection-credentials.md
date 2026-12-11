---
doc_id: ADR-011
title: "ADR-011 — 界面配置数据库口令与服务端加密"
type: adr
status: accepted
version: 1.0.0
updated: 2026-12-03
owner: Product Engineering
related: [ADR-008, FR-ENTRY-010, FR-DATA-001, NFR-SEC-010]
doc_source: manual
---

# ADR-011 — 界面配置数据库口令与服务端加密

## 状态

accepted；负责人在 `result-sync-db` 中明确选择“界面直接填口令”。

## 上下文

规则 7 默认要求凭据只放服务器环境变量文件与 GitHub Secrets。多个报表数据源与同步库需要管理员从界面配置连接，不宜为每个连接增加部署环境变量。现有报表数据源已采用 AES-GCM 加密保存口令。

## 决策

- 仅报表数据源与同步库连接口令允许通过授权管理界面填写，并以 AES-GCM 密文保存于 PostgreSQL；其他平台凭据仍只放服务器环境变量文件与 GitHub Secrets。
- 主密钥 `DATA_SOURCE_KEY` 为 32 字节，只在服务端环境变量中；每次加密生成随机 nonce。数据源附加数据保留 `tenant:{tenant_id}/source:{source_id}`，同步库附加数据为 `sync:target:{target_id}`，密文不可跨用途或记录替换。
- 口令不回显，不进入日志、操作日志、同步错误或最近检查；接口只返回是否已配置。空口令沿用原密文，连接变更仍须重新验证。
- 主密钥缺失、不合法或解密失败时返回 503 并拒绝连接，不降级为明文或无口令。
- 同步库保存仍须验证低权限专用账号、目标库隔离、主机允许名单与 SSL 策略；加密不替代授权与网络限制。

## 后果与轮换

管理员可以配置多个连接，无需改部署文件，但服务端读取主密钥后能够解密口令，数据库备份与密钥必须分离保护。丢失密钥后原密文不可恢复。更换主密钥须在维护期间暂停同步、替换服务器密钥并重启相关进程，再由各连接管理员重新填写全部连接口令、验证后恢复同步；不会自动尝试旧密钥或重新加密已有密文。

## 与 ADR-013 的关系

[ADR-013](ADR-013-integration-query-service.md) 扩展应用密钥的管理员查看例外，并复用 `DATA_SOURCE_KEY`；逐同步库只读连接口令仍按本 ADR 加密且不回显，其他平台凭据边界不变。

## 链接

- [代理规则 7](../../../AGENTS.md#7-ai-代理硬规则)
- [同步设计 D8](../../../openspec/changes/result-sync-db/design.md#d8-运行设置与同步库安全)
- [实体与存储边界](../Data-Model.md)
