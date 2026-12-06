# Proposal

## Why

组织列表和接入应用列表未展示调用方排查问题所需的内部标识，规则调用文档也无法直接带入某个应用的租户授权与凭据。本变更承接 [PRD §4.9 使用入口](../../../docs/10-product/PRD-SaiFlow.md)、[组织管理 FR-SYS-064](../../specs/web-admin/spec.md) 与 [同步查询管理端 FR-ENTRY-027](../sync-query-api/specs/result-sync/spec.md)，按负责人 2026-12-06 确认补充后台标识展示和应用调用示例，保留请求中的 `tenantId`。

## What Changes

- 组织列表增加“租户 ID”列，展示该组织真实的 `tenant_id`；保留名称、状态、企业认证、成员人数、成立时间以及现有搜索、详情跳转和分页。
- 成员人数继续展示现有接口的 `member_count`，沿用当前有效成员统计，不改为席位数、邀请数或成员上限，也不重复新增同义列。
- 接入应用列表增加内部 `id` 列，与认证用 `appid` 明确区分；现有名称、完整凭据、授权摘要、配额、最近调用和管理操作保持可达。
- 每个应用增加“调用示例”按钮。点击后打开弹窗，使用当前应用的 `appid`、当前 `appSecret` 和一组完整授权对，生成包含真实 `tenantId` 与 `ruleCode` 的 POST 请求示例并支持复制。
- 多组授权可在弹窗中切换，租户与规则必须作为一对选择；没有授权时显示说明，不生成虚构的可用请求。
- 生成、切换和复制仅展示文本，不自动调用查询接口，不修改应用、授权、密钥、同步规则或目标数据。
- 请求协议无破坏性变化：`tenantId` 仍是必填字符串，应用仍支持多个租户与规则的精确授权对，密钥仅在 Header 中使用。

## Capabilities

### New Capabilities

无。复用既有后台与同步查询能力，不新增重复 capability。

### Modified Capabilities

- `web-admin`：修改 FR-SYS-064 的组织列表展示范围，增加租户 ID；保留现有成员人数和管理行为。
- `result-sync`：新增 FR-ENTRY-028 的应用内部 ID 展示和 FR-ENTRY-029 的按授权对生成调用示例；依赖 FR-ENTRY-018/021/023/027，不修改查询协议或既有授权语义。

`result-sync` 当前由未归档的 [result-sync-db](../result-sync-db/specs/result-sync/spec.md)、[sync-rule-delete-tenant-select](../sync-rule-delete-tenant-select/specs/result-sync/spec.md) 和 [sync-query-api](../sync-query-api/specs/result-sync/spec.md) 逐步定义。本变更沿用同一 capability 路径，增量仅追加新的展示行为；归档须在上述前置变更之后进行，本轮不归档。

## Non-goals

- 不删除、自动推导或放宽查询请求的 `tenantId`，不限制一个应用只能授权一个租户，也不新增笛卡尔组合权限。
- 不改变成员统计、组织成员管理、席位占用或套餐上限规则。
- 不新增在线接口调试、自动查询、业务响应预览、SDK、导出文件或外部工具集成。
- 不改变同步规则接口详情中的通用占位示例；真实应用凭据仅用于已授权管理员打开的应用调用示例。
- 不扩大普通客户、租户 owner 或下游应用查看管理凭据的权限，不回显任何数据库、OCR 或大模型口令。
- 不引入数据库迁移、新管理接口、查询服务改造、部署配置变更或新的第三方依赖。
- 本轮仅创建提案、两份 delta spec 和 CLI 生成的变更元数据；不创建实施方案或任务文件，不改业务代码，不提交、发布、部署或归档。

## Impact

- **已有数据**：`OrganizationOut` 已返回 `tenant_id` 和 `member_count`；`IntegrationAppOut` 已返回内部 `id`、当前凭据和带 `tenant_id`、`rule_code` 的授权列表，无需新增字段或维护第二份标识来源。
- **前端**：后续实现涉及 `OrganizationsPage.tsx`、`IntegrationAppsPage.tsx`、调用示例弹窗及中英文资源；请求格式沿用 `ApiDetailDrawer.tsx` 的 POST/Header/JSON 约定。
- **测试**：扩展 `organizations.test.tsx` 与 `sync/integration-apps.test.tsx`，验证 ID 与成员数、内部 ID 与 appid 的区别、单/多授权对、复制、空授权、加载失败、密钥轮换后的示例与无自动查询；保留 `sync/api-detail.test.tsx` 的通用文档回归。
- **安全**：应用示例含真实当前凭据，遵循 FR-ENTRY-023 的独立 admin 认证、查看审计、不缓存、不持久存储及不记录凭据要求；提示含密钥的示例不得公开分享。截图中的真实凭据不写入规格、样本或测试。
- **交付边界**：按行为变化 M 级处理，仅落实负责人确认的当前版本范围，不据此引入其他 P1/P2 功能；本轮不声称功能已实现或通过运行验收。

### Traceability

| 需求 | source / depends_on | 验收规格 |
|---|---|---|
| FR-SYS-064 | PRD §4.9、负责人 2026-12-06 确认；FR-SYS-062/073 | [web-admin delta](specs/web-admin/spec.md)，保留 AC-01..03，新增 AC-04..05 |
| FR-ENTRY-028 | 负责人 2026-12-06 确认；FR-ENTRY-027、FR-SYS-062 | [result-sync delta](specs/result-sync/spec.md)，AC-01 |
| FR-ENTRY-029 | 负责人 2026-12-06 确认；FR-ENTRY-018/021/023/027 | [result-sync delta](specs/result-sync/spec.md)，AC-01..05 |
