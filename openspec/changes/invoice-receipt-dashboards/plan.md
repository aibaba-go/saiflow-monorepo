# 发票与收据 Dashboard Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans in the main session. Steps use checkbox syntax for tracking.

**Goal:** 以正式的发票与收据数据交付总览、支出、销售三张 Dashboard，含付款、应付应收、往来方目录与模板报表映射（FR-REPORT-024～043、FR-SYS-211、FR-TEMPLATE-015），取代模拟数据 Dashboard。

**Architecture:** 单据成为正式业务数据时，在同一事务的 savepoint 中，把已确认的 jsonb 按模板报表映射整理为 `business_documents` 的一行（表头级，不建明细表）。jsonb 仍是正本，该表可随时重建。去重、付款状态、账龄在查询时计算，不存派生状态。付款、人工方向与往来方是用户数据，重建时保留。前端沿用 `demo-dashboards` 的组件，改接真实接口。

**Tech Stack:** FastAPI、SQLAlchemy 2 async、Alembic、PostgreSQL 18、openpyxl；React 18、Ant Design 5、TanStack Query、zustand、Vitest。

**Spec:** 本目录 `proposal.md` 与 `specs/{business-dashboards,tenancy,recognition}/spec.md`。

## Global Constraints

- 整理失败不得影响确认、复核与删除（FR-REPORT-041）。
- 金额在 PostgreSQL 中为 `numeric(14,2)`，Python 用 `Decimal`，接口以字符串传输；任何一层不用浮点。
- 每条查询绑定 `tenant_id`，并套用 `tenant_access.submitter_scope`；入口统一经过 `report_service.require(db, ctx, "view")`。
- 不修改 `result_versions.structured` 与 `ocr_raw_results`；目录税号与推算到期日只存报表侧。
- 日志与审计只写对象 ID 和动作，不写金额、名称、税号（沿用 `audit_target` 约定）。
- 迁移不 import 应用代码；前端类型由 `pnpm generate:api-client` 生成，不手写。
- 样本单据含真实企业信息，不进入仓库；测试使用虚构名称，可保留样本的金额与日期。

## Data Model

| 表 | 主键与要点 |
|----|-----------|
| `template_report_mappings` | `template_id` PK；`doc_type`（INVOICE / RECEIPT / NONE）；`fields` jsonb：标准字段 → `group.key`；`status`（SUGGESTED / CONFIRMED）；`revision`；确认人 |
| `counterparties` | `id`；`tenant_id`；`name`；`tax_id` 可空，CHECK 13 位数字；`is_supplier`、`is_customer`；部分唯一索引 `(tenant_id, tax_id) where tax_id is not null` |
| `counterparty_names` | `(tenant_id, name_key, counterparty_id)` PK；`name`；`name_key` 为去空白、小写后的名称。同一 `name_key` 可对应多个往来方，用于发现歧义 |
| `business_documents` | `job_id` PK → `ocr_jobs`；`tenant_id`；类型、单据号及规范化单据号、单据日期、付款条件、到期日与来源（PRINTED / DERIVED / NONE）、双方名称 / 税号 / 分支、业务员、`base_amount` / `discount_amount` / `vat_amount` / `total_amount`、币种、`direction` 与 `direction_manual`、`receipt_standalone`（人工改为独立收据）、`counterparty_id` 与 `counterparty_manual`、`state`（OK / INCOMPLETE / FAILED）与 `issues`、`extras` jsonb、`official_at` |
| `receipt_invoice_links` | `(receipt_job_id, invoice_no_key)` PK；`invoice_no`；`status`（SUGGESTED / CONFIRMED / IGNORED）。所引用的发票在查询时匹配，不存外键 |
| `document_payments` | `id`；`tenant_id`；`document_job_id`；`paid_on`；`amount > 0`；`source`（MANUAL / RECEIPT）；`receipt_job_id` 可空；创建人与时间 |

`organizations.tax_id` 已存在，不新增列。提交人始终由 `ocr_jobs.created_by_user_id` 关联得到，不复制。

**重复组：** `(tenant_id, doc_type, 开票方, 单据号)`。销售单据的开票方为本组织，支出单据为 `counterparty_id`。组内取 `official_at` 最近且 `state = OK` 的一份；付款按整组合计。因此重新扫描已付发票不会丢失付款（AC-FR-REPORT-027-03）。

```text
on_official ──► project() ──► business_documents ──► counted 视图式 CTE
 (savepoint)       │                                  │  范围 → 去重 → 付款合计
                   ├──► counterparties                 ├──► 汇总 / 趋势 / 排行 / 账龄
                   └──► receipt_invoice_links          └──► 单据表 / 待处理 / 导出
document_payments ────────────────────────────────────┘
```

## Decisions in this plan（负责人已于 2026-12-30 确认 1、6、7 及往来方目录的维护权限）

1. **表头级一张表，不建明细表。** 范围内没有指标使用明细；单据明细从已确认 jsonb 读取。以后需要时可从 jsonb 重建。
2. **整理放在 API 进程内，与确认同事务。** 单份单据只有一次小写入，不需要新的后台进程；savepoint 隔离失败。不复用 `app/sync`：它按设计拒绝写入业务库。
3. **历史数据与重试用命令行：** `python -m app.cli report-rebuild [--tenant N] [--failed]`，可重复执行；待处理中的"整理失败"另提供重试按钮。
4. **导出由后端 openpyxl 生成，** 复用 `app/ocr/xlsx.py` 的 `safe_cell`。未完成的演示导出（前端 `xlsx` 依赖）随演示代码一起移除。
5. **路由沿用** `/dashboard`、`/dashboard/expense`、`/dashboard/sales`；往来方目录为 `/counterparties`。
6. **分支：** 从 `feature_demo_dashboards` 建 `feat/invoice-receipt-dashboards`，因为要复用的组件只在该分支。
7. **先部署 TEST。** Production 须负责人另行确认，且先填写组织税号。

## Review Focus

- 重复扫描、删除、重建后付款不丢失（任务 5、6）。
- 引用发票的收据不重复计入支出或销售（任务 5）。
- 没有"数据浏览"的成员看不到他人金额、往来方与导出内容（任务 6、7、8）。
- 每个数字与其下钻列表、导出文件合计一致（任务 7）。
- 并发付款不能超过未付金额（任务 6）。

---

### Task 1: ADR、术语与数据模型文档

**Files:** 新建 `docs/30-design/adr/ADR-016-report-summary-tables.md`；修改 `docs/30-design/Data-Model.md`、`docs/10-product/Glossary.md`、`docs/10-product/PRD-SaiFlow.md`（OQ-5、OQ-8 决议）、`docs/20-requirements/functional/EPIC-07-operational-reporting.md`（链接到新 capability）。

- [x] ADR：为何启用 PRD §4.7 方式 B（统一不同模板的字段含义、方向、去重，而非性能）；jsonb 为正本、汇总表可重建；不采用同步库、触发器、物化视图的原因。
- [x] Glossary：新增支出、销售、结余（Balance）、未付金额（Unpaid amount）、应付、应收、单据方向、付款记录、往来方、模板报表映射；修订 Receipt（可能在付款前随货开出）。
- [x] 提交，检查点 1。

### Task 2: 表结构（FR-REPORT-025、031、040、042）

**Files:** 新建 `services/api/app/models/business_document.py`、`services/api/alembic/versions/0036_business_dashboards.py`；修改 `app/models/__init__.py`；测试 `tests/integration/test_business_schema.py`、`test_migrations.py`。

- [ ] 写测试并确认红灯：税号 CHECK 与租户内唯一；付款金额必须大于 0；应用角色有读写权限；升级与降级可执行，已有付款记录时拒绝降级。
- [ ] 实现模型与迁移。索引：`business_documents (tenant_id, direction, doc_date)`、`(tenant_id, doc_no_key)`、`(counterparty_id)`；`document_payments (document_job_id)`、`(receipt_job_id)`。
- [ ] 运行 `uv run pytest tests/integration/test_business_schema.py tests/integration/test_migrations.py`；提交。

> **进度（2026-12-30）：** 代码与测试完成。已合入 `develop`（其占用迁移 0035 与 ADR-015），本变更使用 ADR-016 与迁移 0036、0037。

### Task 3: Receipt 模板与预置映射（FR-TEMPLATE-015、FR-REPORT-040）

**Files:** 新建 `app/ocr/seed/receipt.json`、`alembic/versions/0037_receipt_template.py`；测试 `tests/integration/test_ocr_schema.py`、`tests/unit/ocr/test_receipt_template.py`。

**Interfaces:** 迁移按 0010 的方式载入 0009，将其 `SEED_CODES` 设为 `("receipt",)` 后调用 `seed_templates`；随后为 `tax_invoice`、`receipt` 写入 CONFIRMED 映射，为 `billing_note` 写入 NONE。金额字段标注现有 `role`，使 FR-OCR-013 的金额检查生效。

- [ ] 写测试并确认红灯：预置两次版本数不变（AC-FR-TEMPLATE-015-01）；模板通过 `validate_template`；映射路径在当前版本中全部存在；已有断言"只有两个系统模板"的测试改为三个。
- [ ] 实现模板。说明中写明：标题特征、合计只取印有合计的最后一页、被遮挡的税号不得补全、引用发票号只取明确标注的号码。
- [ ] 用 3 页收据样本合并的 PDF 在本地走真实 OCR 与大模型一次（付费调用，执行前先征得负责人同意），结果只记入 `verification.md`（AC-FR-TEMPLATE-015-02、03）。
- [ ] 提交。

> **进度（2026-12-30）：** 模板、映射与测试完成。真实 OCR 走查（TextIn + DeepSeek，每份一次）：3 张税务发票的单据号、日期、税号与金额全部正确；3 页收据以 0.98 匹配 Receipt，但 TextIn 对整份文件只返回第 1 页的内容（完整响应显示 3 页都已解析），合计在第 3 页，因此以 PRIMARY_MISSING 未转换。已改为本系统拆页后逐页识别（FR-OCR-030，`app/ocr/engines.py`、`files.split_pages`）。修正后以真实 TextIn 与 DeepSeek 重测（不经数据库；第 1、2 页用 `page_start` 取得，第 3 页用拆页取得）：25 行明细合计 1,837,425.00，折扣、合计、日期与买方税号全部正确，被遮挡的卖方税号为空，AC-FR-TEMPLATE-015-02、03 的内容符合。OCR 单元测试 302 项通过；因本机 Docker 停止，识别相关集成测试尚未重跑。模板只在当前版本包含全部映射字段时预置为 CONFIRMED。

### Task 4: 整理规则（纯函数；FR-REPORT-025、026、028～030）

**Files:** 新建 `app/business/__init__.py`、`app/business/{fields,project,due_date,direction}.py`；测试 `tests/unit/business/test_*.py`。

**Interfaces:**
- `STANDARD_FIELDS`：键、类型、是否必须映射。
- `extract(structured, mapping) -> Extracted`：复用 `amounts.parse` 与 `normalize.normalize_value`；未映射的表头字段进入 `extras`。
- `due_date(doc_date, printed, term) -> tuple[date | None, Literal["PRINTED", "DERIVED", "NONE"]]`。
- `direction(own_tax_id, seller_tax_id, buyer_tax_id) -> Literal["SALES", "EXPENSE", "UNKNOWN"]`。
- `issues(extracted) -> list[str]`：缺少的必需字段、非泰铢。

- [ ] 写测试并确认红灯：
  - 到期日：印有 2026-08-24；"เงินสด"；"30 วัน"、"45 Days"、"60"；空白（AC-FR-REPORT-030-01）。
  - 方向：卖方、买方、都不同、都相同、税号带连字符或不完整（AC-FR-REPORT-026-01）。
  - 不含 VAT 金额缺失时以合计减 VAT 计算；VAT 0.00 的收据；整单折扣（AC-FR-REPORT-029-02）。
  - 收据缺单据日期时用送货日期；合计为空时为 INCOMPLETE（AC-FR-REPORT-025-02）。
- [ ] 实现，运行 `uv run pytest tests/unit/business`；提交。

> **进度（2026-12-30）：** 完成。规则测试因依赖仍在安装，未单独跑出红灯。

### Task 5: 写入、去重与生命周期（FR-REPORT-027、028、041、043）

**Files:** 新建 `app/services/business_document_service.py`、`app/services/counterparty_service.py`；修改 `app/services/review_service.py`（两处 `sync_service.on_official` 之后）、`app/services/job_service.py`（`delete_results`）、`app/cli.py`；测试 `tests/integration/test_business_projection.py`、`tests/integration/business_helpers.py`。

**Interfaces:**
- `on_official(db, job) -> None`：仅组织租户；在 `db.begin_nested()` 中整理并 upsert，出错时回滚 savepoint，写入 `state = FAILED` 与错误代码，记录日志，不抛出。
- `on_results_deleted(db, job) -> None`：付款转归同组其余单据，没有其余单据时删除；删除由该收据产生的付款；删除该行。
- `rebuild(db, tenant_id=None, *, failed_only=False, template_id=None) -> Counts`：每份单据单独提交；保留人工方向、人工往来方、独立收据标记、付款与建议状态。
- `counterparty_service.match(db, tenant_id, role, name, tax_id) -> Match`：税号 → 名称 → 新建；以唯一索引加 `ON CONFLICT` 处理并发新建。

- [ ] 写测试并确认红灯：AC-FR-REPORT-025-01、028-01～03、041-01～03、043-01～03；个人租户不产生行；两份同供应商单据并发确认只建一个往来方。
- [ ] 实现并接入两处 `on_official` 与 `delete_results`；实现 `report-rebuild` 命令。
- [ ] 运行新测试及 `test_reviews.py`、`test_results.py`、`test_sync_registration.py`；提交，检查点 2。

> **进度（2026-12-30）：** 代码与测试完成。合入 `develop` 后完整后端回归分九段运行，2,758 项在首跑或重跑中通过：4 项因系统模板增至三个而更新预期，2 项为数据库连接超时，重跑通过。另加状态 EXCLUDED：映射改为不计入时保留付款。

### Task 6: 付款、现结单据与付款建议（FR-REPORT-031、032、044）

**Files:** 新建 `app/services/payment_record_service.py`、`app/schemas/business.py`、`app/routers/business_documents.py`；修改 `app/main.py`；测试 `tests/integration/test_document_payments.py`。

**Interfaces（前缀 `/api/v1/business-documents`）：**
- `POST /{job_id}/payments`、`DELETE /{job_id}/payments/{id}`
- `POST /{receipt_job_id}/links/{invoice_no_key}/confirm`（可带日期与金额）、`.../ignore`
- `PATCH /{job_id}`：`direction`、`standalone`、`counterparty_id`；`POST /{job_id}/retry`

现结（FR-REPORT-044）：`business_documents` 增加 `paid_at_issue`（整理时计算）与 `unpaid_manual`（人工，重新整理时保留），直接改尚未发布的迁移 0036；`PATCH` 增加 `unpaid`。重复组内任一份为 `unpaid_manual` 时整组按未付款。

写入前取得本组织的付款锁（`lock_payments`，事务级 advisory lock；删除识别结果也取得同一把锁），再计算未付金额；权限沿用 `job_service.require_edit`。超额返回 422 `payment_exceeds_unpaid` 与当前未付金额。建议响应含 `excess`（收据合计减去发票未付金额，大于 0 时）。

- [x] 写测试并确认红灯：AC-FR-REPORT-044-01～03、031-01～03、032-01～03、027-03；两个并发付款合计超过未付金额时只有一个成功；一份收据的付款总额不超过收据合计；审计中没有金额。
- [x] 实现；提交。

> **进度（2026-12-30）：** 完成，另有 `GET /{job_id}` 返回付款状态、付款记录与建议。任务 7 沿用以下规则：
> - 付款、`unpaid_manual` 与独立收据标记按整个重复组判断；最近一份 OK 的扫描件为计入的一份，付款合计包含组内所有状态的扫描件。
> - 确认建议还须能核验所引用的发票；看不到该发票的用户只知道"已找到"，看不到金额。
> - 引用现结发票的收据不产生建议，不列入待处理。`excess` 只在收据所引用的发票全部可知时给出，多张发票时按合计比较。
> - 已有付款时不得改变方向，返回 409 `document_has_payments`。
> - 删除发票识别结果且没有其他扫描件时，由收据产生的付款一并移除，收据的建议恢复为待确认；删除仍有其他扫描件的收据时，其付款转归其他扫描件。
> - 人工改为独立收据后，若所引用的发票之后入库，两者都会计入；任务 7 须在待处理中列出这种情况。
> - 实现代码先于集成测试首次运行，没有单独确认红灯。

### Task 7: 统计查询与导出（FR-REPORT-024、027、029、033～039）

**Files:** 新建 `app/repositories/business_query.py`、`app/services/business_dashboard_service.py`、`app/routers/business_dashboards.py`；测试 `tests/integration/test_business_dashboards.py`、`tests/unit/business/test_periods.py`。

**Interfaces（前缀 `/api/v1/business-dashboards`）：**
- `GET /{overview|expense|sales}?from&to&compare`：一次返回整页数据；参数为已解析的日期，比较期间由后端计算。
- `GET /{expense|sales}/documents?…`：筛选 `counterparty`、`aging`、`month`、`duplicate_group`、`salesman`，分页并返回合计。
- `GET /attention`：按原因分组的待处理数量与列表。
- `GET /{expense|sales}/export?…`：.xlsx，需要 `view` 与 `export`。

一条 SQL（`business_query.counted`）返回范围内去重后的全部计入单据及其付款；汇总、列表与导出都由 `app/business/dashboard.py` 的纯函数从同一批行计算，`select` 是唯一决定"哪些单据构成某个数字"的地方，因此三者必然一致。付款与人工标记按全租户的重复组合计，计入哪一份则在用户可见的扫描件中选择。在 `REPEATABLE READ READ ONLY` 事务中执行，超时 10 秒返回 503 `query_timeout`；计算在线程中执行，不阻塞其他请求。

- [x] 写测试并确认红灯：
  - 金额：AC-FR-REPORT-029-01、033-01、033-02、034-01、034-02、035-01、035-02、036-01、036-02。
  - 比较：AC-FR-REPORT-037-01；2 月 29 日、年初至今、无可比数据。
  - 范围：AC-FR-REPORT-024-01～03；没有"数据浏览"的成员在列表、待处理与导出中都看不到他人单据。
  - 一致性：每个排行项、账龄段与月份的数字等于其列表合计（AC-FR-REPORT-038-01）；导出 46 行（AC-FR-REPORT-039-01、02），以 `=` 开头的名称不成为公式。
- [x] 实现；以 5 万行合成数据查看执行计划，记录到 `verification.md`。
- [x] 提交，检查点 3。

> **进度（2026-12-30）：** 完成，与初稿的差别及前端须知：
> - 列表与导出的付款状态、付款日期为当前值；账龄、逾期、即将到期按截止日计算，对应 `owed_at_cutoff`。
> - `compare` 为 `month` / `mtd` / `ytd` / `custom`，因为 1 月 1 日起的期间无法只凭日期区分本月与年初至今。
> - `overview` 也支持列表与导出（两个方向合并）。待处理另列"独立收据所引用的发票已入库"。
> - 5 万份合成单据：主查询 0.28 秒，各接口约 2.4–2.8 秒（本机）。耗时主要在传输与转换行，随单据数线性增长。

### Task 8: 本组织税号与往来方目录接口（FR-SYS-211、FR-REPORT-026、042）

**Files:** 修改 `app/services/organization_service.py`、`app/routers/organizations.py`、`app/schemas/organization.py`、`app/services/verification_service.py`；新建 `app/routers/counterparties.py`；测试 `tests/integration/test_org_tax_id.py`、`test_counterparties.py`。

**Interfaces:** `PUT /api/v1/organizations/{tenant_id}/tax-id`（仅 owner）；`/api/v1/counterparties` 的列表、新增、修改、删除与 `POST /{id}/merge`。税号变更（含企业认证批准）在同一事务中重新判断未经人工指定的单据方向。

- [x] 写测试并确认红灯：AC-FR-SYS-211-01～03、AC-FR-REPORT-026-02、042-01～03；合并时单据、名称、身份一并转移；有单据的往来方不能删除；跨租户 ID 返回 404。
- [x] 实现；提交。

> **进度（2026-12-30）：** 完成，补充：
> - 往来方另存 `other_tax_ids`（直接加入尚未发布的迁移 0036）：合并来源的税号、被更正但单据上仍印着的旧税号。否则下一次扫描或重新整理会重新建立已合并的往来方。把其中一个税号填到另一往来方时，自动从原处移除并重新匹配。
> - 付款锁、目录锁合为一把组织级锁（`counterparty_service.lock`），整理单据、付款、目录与本组织税号变更依次执行。因此确认单据时也短暂持有该锁。
> - 组织详情返回 `tax_id` 与 `tax_id_verified`；后者为真时不可手工修改。admin 直接标为已认证但没有认证资料的组织仍可修改。

### Task 9: 模板报表映射（FR-REPORT-040）

**Files:** 新建 `app/services/template_report_mapping_service.py`；修改 `app/routers/template_management.py`、`app/routers/admin_templates.py`、`app/services/template_management_service.py`（`activate` 返回失效的映射）；测试 `tests/integration/test_template_report_mapping.py`。

**Interfaces:** `GET/PUT …/{template_id}/report-mapping`。建议规则依次为：字段 `role` → 与系统模板相同的 key → 名称关键词（英 / 泰 / 中）；不调用大模型。确认后执行 `rebuild(template_id=…)`。启用新版本使映射失效时返回 409 `report_mapping_broken`，带 `confirm=true` 重试后继续，映射退回 SUGGESTED。

- [x] 写测试并确认红灯：AC-FR-REPORT-040-01～03；类型不符的字段（如把文本映射到金额）被拒绝；组织不能修改系统模板的映射。
- [x] 实现；提交。

> **进度（2026-12-30）：** 完成，补充：
> - 映射另存 `fallbacks`（迁移 0036）：模板字段改名并重新确认后，旧版本单据仍按旧字段名读取，不会变成"缺少合计"。
> - 映射失效、等待重新确认期间，已计入的单据保持计入；用新版本确认的单据列入"模板未映射"。
> - 确认后在同一请求中重新整理该模板的单据并返回各状态数量；单据很多时请求较慢。

### Task 10: 前端 Dashboard（FR-REPORT-024、033～039）

**Files:** `git mv apps/web-pc/src/demo-dashboards apps/web-pc/src/dashboards`；新增 `dashboards/api.ts`、`dashboards/components/{AgingBar,PaymentDialog,AttentionPanel}`；改写 `OverviewDashboard.tsx`、`CategoryDashboard.tsx`、`types.ts`、`store.ts`、`period.ts`；i18n 改为 `dashboards.{en,th,zh}.ts`；`pages/DashboardPages.tsx`；`App.tsx`、`layout/AppLayout.tsx`。
删除：`mockData`、`aggregate`、`insights`、`useDemoData`、`DemoReminders`、`InsightList`、`RecommendationList` 及其测试；`VITE_DEMO_DASHBOARDS`（`config.ts`、`frontend.Dockerfile`、`deploy.yml`、`workflow-config.test.sh`）；`xlsx` 依赖。

- [x] 运行 `pnpm generate:api-client`。
- [x] 写测试并确认红灯：菜单按 `useReportAccess().view` 显示，否则地址显示与不存在页面相同的结果；切换租户后旧响应不显示；期间跨页保留（AC-FR-REPORT-037-02）；空月份不画点；点击账龄段打开对应列表；无税号提示；加载失败可重试；无"导出"权限时没有按钮。
- [x] 实现三页。固定说明文字：结余口径、应付应收不含未扫描的历史单据、未扣减贷项通知单、推算到期日。
- [x] 运行 `pnpm --filter @saiflow/web-pc test lint build` 与 `bash scripts/tests/workflow-config.test.sh`；提交，检查点 4。

> **进度（2026-12-30）：** 三张页面完成，已用虚构数据在本机真实 API 上截图核对（en / th / zh）。与初稿的差别：
> - 支出与销售共用 `SideDashboard.tsx`；图表与条形图放在 `components/{TrendChart,parts,DocumentsCard,PeriodBar}.tsx`。
> - 点击一个数字时，列表只显示构成该数字的单据；再点另一个数字会替换，不叠加，因此列表合计始终等于该数字。
> - 付款对话框、待处理面板、税号填写入口页在任务 11。

### Task 11: 前端付款、待处理、目录与映射（FR-REPORT-031、032、038、040、042，FR-SYS-211）

**Files:** `dashboards/components/PaymentDialog`、`AttentionPanel`；新增 `pages/CounterpartiesPage.tsx`、`templates/ReportMappingCard.tsx`；修改 `orgs/OrgCards.tsx`、`pages/TemplateEditPage.tsx`；`apps/web-admin/src/pages/TemplateEditPage.tsx`；测试同目录。

- [x] 写测试并确认红灯：付款默认今日与未付金额；超额时显示未付金额且不关闭对话框；建议显示"收据比发票未付金额多 8,323.63"（AC-FR-REPORT-032-03）；每种待处理原因都有对应操作；合并前确认；映射缺少必需字段时指出；已认证组织的税号只读。
- [x] 实现；三语文案键一致；提交。

> **进度（2026-12-30）：** 完成，已在本机真实 API 上逐页走查。与初稿的差别：
> - 映射表单为 web-pc 与 web-admin 共用，放在 `packages/ui/src/components/ReportMappingForm`。
> - 付款、现结改为未付款、确认付款建议都在同一个 `PaymentDialog`；待处理的"查看"也打开它。
> - 单据列表的每一行返回 `can_edit`，无权核验的用户只能查看付款。
> - 负责人于 2026-12-30 要求：在个人账号中打开 Dashboard 时说明原因并列出可用组织（AC-FR-REPORT-024-04）。

### Task 12: 收尾验证

**Files:** 新建 `openspec/changes/invoice-receipt-dashboards/verification.md`；更新 `docs/30-design/openapi.json`、`API-Spec.md`（生成）、`docs/deployment/README.md`（`report-rebuild` 步骤）。

- [ ] 后端 `uv run ruff check . && uv run pytest`；前端 `pnpm test && pnpm lint && pnpm build`。
- [ ] 逐条记录 AC → 测试 → 结果，并在英 / 泰 / 中界面走查。
- [ ] 以样本端到端走查：发票 → 支出 → 应付 → 标记付款 → 重复扫描 → 应付不变。
- [ ] 代码审查；负责人确认后部署 TEST：迁移 → 填写组织税号 → `report-rebuild` → 核对合计。
- [ ] 归档本变更；`demo-dashboards-web-pc` 以 `--skip-specs` 归档，注明由本变更取代。

## Checkpoints（需负责人确认）

1. 开工前：Decisions 1–7，以及任务 1 的 ADR。
2. 任务 5 后：真实发票整理结果的抽查（方向、到期日、往来方）。
3. 任务 7 后：接口数字与人工计算核对。
4. 任务 10 后：三张页面截图。
5. 任务 12 后：是否部署 TEST；Production 另行确认。
