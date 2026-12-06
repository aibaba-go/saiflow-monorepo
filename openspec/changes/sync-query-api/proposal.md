# Proposal

## Why

同步库已承接正式业务数据，但下游应用尚无受控的查询入口，需要按规则编号、租户、时间与分页获取 JSON，而不是直接连接数据库。本变更承接 [PRD §4.4](../../../docs/10-product/PRD-SaiFlow.md)、[EPIC-04](../../../docs/20-requirements/functional/EPIC-04-entry-archiving.md) 的集成诉求，并按负责人 2026-12-04 确认的接口逻辑与三页管理端设计，扩展原先“只写同步库、消费由其他服务负责”的边界。

## What Changes

- 在既有同步规则上增加独立的 API 发布状态；首次发布生成唯一 `ruleCode`，取消发布与再次发布保留编号。发布直接读取目标表的当前存量，不重跑同步，不区分发布前后数据。
- 多条规则共用目标表、无法区分来源规则时仍允许发布；`ruleCode` 定位查询配置，不是来源规则过滤条件。租户授权与实际数据归属校验仍强制执行。
- 增加 `POST /api/integration/v1/query`，JSON 请求体接收 `ruleCode`、`tenantId`、`from` 或 `timestemp`、`page`、`pageSize`；`appid` 与 `appSecret` 只放请求 Header，每次直接校验，不换取临时令牌，不传 `stepKey`。
- 支持 `from` 的 `yyyy-MM-dd HH:mm:ss` 格式（Asia/Bangkok）或数字型 Unix 毫秒 `timestemp`，两者互斥；都不传时查询存量。按单据分页，返回表头字段与完整明细数组组成的嵌套 JSON。
- 增加接入应用管理：生成凭据、启停、密钥轮换、成对的租户与规则授权、调用频率与并发上限。仅平台管理员可见的应用列表和详情始终完整显示 `appSecret` 并可复制；密钥加密保存，不进入日志或普通查询响应。
- 部署独立只读查询服务的两个无状态副本，经 Caddy 健康检查与负载均衡；同步库默认复用写入账号的只读会话，独立只读账号可选，配合有界连接池、跨副本应用限流与并发控制、查询超时和响应规模限制，不扩展同步写入 worker。
- 沿用 admin 后台样式落地已确认的同步规则、接入应用、查询监控三页；监控调用统计、P95、非成功分布、请求记录、副本与同步库健康、同步积压。运行设置增加查询相关上限。

## Capabilities

### New Capabilities

无独立新 capability；不另建与 `result-sync` 重复的下游查询能力目录。

### Modified Capabilities

- `result-sync`：新增规则发布、只读嵌套查询、应用凭据与租户授权、性能保护、双副本可用性及管理监控。增量仅使用 `ADDED Requirements`，不重写既有写入、撤销、重试和删除契约。

该 capability 当前由 [result-sync-db](../result-sync-db/specs/result-sync/spec.md) 定义，尚未进入主规格；[sync-rule-delete-tenant-select](../sync-rule-delete-tenant-select/specs/result-sync/spec.md) 补充删除与租户选择行为。本变更沿用相同 `result-sync` 路径，归档顺序须为前置同步库变更、删除规则变更、本变更，避免覆盖或遗漏既有契约；本次不执行归档。

## Non-goals

- 不实现新的定时抽取、重复同步链路、ERP 推送适配器或目标表 DDL；现有准实时同步机制保持不变。
- 不建立发布数据副本、按来源规则隔离的专用表，或以缺少来源规则标记为由禁止共表发布。
- 不提供 CDC、删除通知、可靠增量事件流、exactly-once 投递、跨请求固定快照或任意 SQL/表/列查询。
- 不提供临时令牌交换、客户端 `stepKey`、浏览器直连数据库或普通租户管理接入应用的权限。
- 不把两个容器副本解释为 VPS、Caddy 或 PostgreSQL 的主机级高可用；不新增外部通知渠道或自动报警系统。
- 本次只产出 `proposal.md` 与 `specs/result-sync/spec.md`，以及 CLI 生成的变更元数据；不生成实施方案、任务文件，不改业务代码或产品级文档，不提交、发布或部署。

## Impact

- **后端与数据**：后续实现涉及同步规则的发布身份和查询配置、应用与授权、加密凭据、请求记录及指标；查询服务读取已授权同步库的配置和目标表，默认复用同步写入账号的只读会话，独立只读账号可选（负责人 2026-12-06 修订）。实体登记、迁移与字段结构在实施阶段确定。
- **前端**：既有同步规则页增加发布/取消发布、编号、筛选及接口详情；新增接入应用与查询监控入口，保留原同步管理操作、独立 admin 认证及中文/英文支持。
- **部署**：后续调整 Compose、Caddy 路由、只读账号、连接池、健康检查及跨副本配额协调；未配置或留空 `QUERY_DB_PASSWORD` 时自动使用 `SYNC_DB_PASSWORD`，业务库受限查询角色与同步库账号的权限边界保持不变（负责人 2026-12-06 修订）；不预设必须引入 Redis 等新基础设施。
- **安全边界**：[ADR-011](../../../docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md) 当前例外仅覆盖连接口令，并不允许其明文回显。本需求新增“应用密钥可由平台管理员持续查看”的明确例外：AES-GCM 密文存 PostgreSQL，主密钥只在服务端环境变量；实施前须同步更新相关 ADR、架构和代理入口的凭据边界，不扩展 OCR、大模型或数据库口令回显权限。持续显示密钥的共享屏幕、截图风险已在设计确认中说明。
- **文档与追溯**：新增 `FR-ENTRY-016` 至 `FR-ENTRY-027`，行为与对应 Gherkin AC 以 [delta spec](specs/result-sync/spec.md) 为正本；依赖 `FR-ENTRY-010/011/012`，遵守 [NFR](../../../docs/20-requirements/non-functional/NFR.md) 的最小权限、独立 admin 认证、审计和 PDPA 约束。负责人本次确认纳入当前交付，不据此提前实现其他 P1/P2 能力。正式 API 文档后续仍由后端 OpenAPI 生成。

### Traceability

所有新增需求的 `source` 为 Why 中引用的 PRD §4.4、EPIC-04 和负责人本次确认；术语沿用 [Glossary](../../../docs/10-product/Glossary.md)。本增量不修改 `FR-ENTRY-010/011/012` 的同步、撤销与删除行为。共同约束为 `NFR-SEC-003/004/005/007/011`、`NFR-REL-001/003`；`realized_in` 为查询接口和三个管理页面，实体、字段及正式 OpenAPI 在实施阶段落实。

| 需求 | 范围 | depends_on | verified_by |
|---|---|---|---|
| FR-ENTRY-016 | 规则发布与查询身份 | FR-ENTRY-010/011 | AC-FR-ENTRY-016-01..05 |
| FR-ENTRY-017 | 目标表查询配置 | FR-ENTRY-012 | AC-FR-ENTRY-017-01..03 |
| FR-ENTRY-018 | POST 与时间请求协议 | FR-ENTRY-016/017 | AC-FR-ENTRY-018-01..04 |
| FR-ENTRY-019 | 单据嵌套 JSON | FR-ENTRY-017 | AC-FR-ENTRY-019-01..04 |
| FR-ENTRY-020 | 单据分页与读一致性 | FR-ENTRY-018/019 | AC-FR-ENTRY-020-01..03 |
| FR-ENTRY-021 | 应用认证与租户授权 | FR-ENTRY-016/022 | AC-FR-ENTRY-021-01..04 |
| FR-ENTRY-022 | 接入应用与密钥轮换 | FR-ENTRY-016 | AC-FR-ENTRY-022-01..03 |
| FR-ENTRY-023 | 密钥常显与保密边界 | FR-ENTRY-022 | AC-FR-ENTRY-023-01..03 |
| FR-ENTRY-024 | 限流与查询资源保护 | FR-ENTRY-020/021 | AC-FR-ENTRY-024-01..03 |
| FR-ENTRY-025 | 只读隔离与双副本 | FR-ENTRY-024 | AC-FR-ENTRY-025-01..03 |
| FR-ENTRY-026 | 查询记录、统计与健康 | FR-ENTRY-025 | AC-FR-ENTRY-026-01..03 |
| FR-ENTRY-027 | 已确认的管理端页面 | FR-ENTRY-016..026 | AC-FR-ENTRY-027-01..04 |

### 已确认页面参考

2026-12-04 确认的三张静态设计图：[同步规则](../../../temp/sync-api-design-20261204-01-rules.png)、[接入应用](../../../temp/sync-api-design-20261204-02-apps.png)、[查询监控](../../../temp/sync-api-design-20261204-03-monitor.png)。这些是 `temp/` 中的临时评审参考，图中数据与凭据为示例；不得作为正式运行或验收证据，行为要求已完整落入 delta spec，不依赖图片持续存在。

### 实施阶段待定细节

除已确认的分页默认 100、最大 500 单据外，查询超时、响应字节/明细规模上限、限流配置范围及监控保留策略须在实施方案中结合容量与既有 PDPA 策略明确；本提案不承诺未经实测的吞吐量、P95 SLA 或保留天数。跨副本状态协调、授权失效传播和索引方案须在方案中落实，但不得改变直接 Header 认证、取消发布立即阻断新查询及租户隔离的已确认行为。只有明细的规则按来源单据身份分组返回明细数组，不虚构表头；该边缘形态作为最小约定写入规格。
