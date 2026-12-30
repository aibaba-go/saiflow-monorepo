---
doc_id: DES-003
title: "SaiFlow — API 规范"
type: api
status: active
version: 2.11.0
updated: 2026-12-30
owner: Product Engineering
source: "services/api（FastAPI 导出的 OpenAPI）"
related: [STD-004, FR-PLAT-004]
doc_source: generated
---

# SaiFlow — API 规范

> API 契约以实际后端导出的 [`openapi.json`](./openapi.json)（业务与管理接口）及 [`openapi-integration.json`](./openapi-integration.json)（独立同步查询服务）为唯一来源，禁止手工编辑（`Directory-Structure.md` 规则 5）。本页只说明如何获得与使用它。

- **重新生成：** 在仓库根执行 `pnpm generate:api-client`：先由 `services/api` 导出两份 OpenAPI，再从业务与管理接口生成前端接口客户端 `packages/api-client/src/generated/schema.ts`。
- **一致性：** CI 的 `contract` 任务重新生成两者，与仓库中的版本不一致时失败（FR-PLAT-004）。
- **运行时：** 后端在 `GET /api/v1/openapi.json` 提供同一份描述；接口前缀为 `/api/v1`。
- **修改接口：** 改 `services/api/app/routers/` 与 `app/schemas/` 中的代码，再重新生成；本页只维护导航说明，不定义接口契约，不手改 `openapi.json`。
- **旧契约：** v1 的接口描述与本页旧内容见 git tag `legacy-v1`。

## Stripe 自动续费与客户门户接口导航（FR-SYS-173～207）

客户接口为 `/api/v1/billing/payments`（创建与列表）、`/result`（只读结果）、`/{id}/resume`、`/{id}/cancel`、`/{id}/recheck`；在同一前缀下增加 `GET /subscription`、`GET /invoices`（只读历史）、`POST /subscription/sync`（显式核对）和 `POST /portal`（无请求体／查询参数、当前租户绑定、响应 no-store）。平台管理员保留链接与订单管理，增加 `/api/v1/admin/payment-subscriptions`、`/api/v1/admin/payment-invoices` 及关系 `/{id}/recheck`。写操作要求当前会话与 CSRF 请求头。通知接收于 `/api/v1/payments/stripe/webhook`，仅用 Stripe 原始请求签名授权。参数、状态与响应的唯一契约见生成的 `openapi.json`；安全与配置决策见 [ADR-015](adr/ADR-015-stripe-recurring-subscriptions.md)。

## 发票与收据 Dashboard 接口导航（FR-REPORT-024～044、FR-SYS-211）

金额与百分比均为字符串。除组织税号与模板映射外，访问条件同"报表查看"；修改单据还须能核验该单据。

| 分组 | 路径与方法 |
|------|------------|
| Dashboard | `GET /api/v1/business-dashboards/{overview,expense,sales}`、`GET …/{view}/documents`、`GET …/{view}/export`、`GET …/attention` |
| 单据与付款 | `GET/PATCH /api/v1/business-documents/{job_id}`、`POST …/payments`、`DELETE …/payments/{id}`、`POST …/links/{发票号}/confirm`、`POST …/links/{发票号}/ignore`、`POST …/retry` |
| 往来方目录 | `GET/POST /api/v1/counterparties`、`PUT/DELETE …/{id}`、`POST …/{id}/merge` |
| 本组织税号 | `PUT /api/v1/organizations/{tenant_id}/tax-id` |
| 模板报表映射 | `GET/PUT /api/v1/managed-templates/{id}/report-mapping`、`GET/PUT /api/v1/admin/templates/{id}/report-mapping` |

| 状态 / 错误码 | 含义 |
|----------------|------|
| 422 `payment_exceeds_unpaid` / `payment_exceeds_receipt` | 超过未付金额或收据剩余金额，详情含当前金额 |
| 409 `document_not_counted` / `document_has_payments` | 单据未计入，或已有付款记录，不能执行 |
| 409 `counterparty_tax_id_taken` / `counterparty_in_use` | 税号已被其他往来方使用；仍有单据使用该往来方 |
| 409 `report_mapping_broken` | 新版本缺少已映射字段，带 `confirm: true` 重试后启用，映射待重新确认 |
| 503 `query_timeout` | 统计查询超过 10 秒 |

## 数据同步管理接口导航（FR-ENTRY-010/011）

以下路径均以 `/api/v1/admin/sync` 为前缀，只接受平台管理员会话；写操作要求 `X-Requested-With: SaiFlow`。完整参数与返回类型见生成的 OpenAPI。

| 分组 | 路径与方法 |
|------|------------|
| 同步库 | `GET/POST /targets`、`GET /targets/defaults`、`POST /targets/test`、`GET/PUT/DELETE /targets/{id}`、`POST /targets/{id}/status` |
| 运行设置 | `GET/PUT /settings/runtime` |
| 目标表元数据 | `GET /targets/{id}/tables`、`GET /targets/{id}/tables/{name}` |
| 模板来源与样例 | `GET /templates/{id}/sources`、`GET /templates/{id}/sample-jobs`、`GET /templates/{id}/sample-jobs/{job_id}`、`GET /templates/{id}/ddl-suggestion` |
| 规则与版本 | `GET/POST /rules`、`GET/PUT/DELETE /rules/{id}`、`POST /rules/{id}/copy`、`POST /rules/{id}/status`、`GET /rules/{id}/versions` |
| 草稿辅助 | `POST /rules/presets`、`POST /rules/sql-example`、`POST /rules/validate`、`POST /rules/preview`、`POST /rules/dry-run` |
| 同步记录 | `GET /events`、`POST /events/retry`、`POST /events/delete` |
| 补数与概览 | `POST /rules/{id}/backfill`、`GET /overview` |

删除预览返回整个“任务 + 规则”的记录数、任务数和同步库；执行返回 202 与 PURGE 事件 ID，目标数据删除成功后才移除同步记录，不删除 SaiFlow 任务或结果。删除规则（`DELETE /rules/{id}?revision=`）：从未产生同步记录时立即删除并返回 `{deleted: true, jobs: 0}`；否则规则进入 `DELETING`，为每个任务登记 PURGE，返回 `{deleted: false, jobs}`，同步库数据清理完后连同记录、版本一并删除；清理失败时规则保留，可再次删除重试。规则返回值含 `tenant`（名称与类型），复制可传 `tenant_id` 改变或清空租户。补数的日期按 Asia/Bangkok 计算，含起止两天。试运行实际执行后回滚，不登记同步事件。口令不出现在返回值中。

| 状态 / 错误码 | 含义 |
|----------------|------|
| 401 | 缺少有效平台管理员会话，普通成员会话也不授权 |
| 403 | 写请求缺少 CSRF 请求头 |
| 409 `sync_revision_conflict` | 修订已变化，应刷新后重新编辑 |
| 409 `sync_rule_deleting` | 规则正在删除，编辑、启停、复制与补数均不执行 |
| 409 `sync_target_in_use` | 同步库被规则引用，详情列出规则名 |
| 409 `sync_target_disabled` / `sync_no_target` | 目标已停用，或新建规则时没有启用的同步库 |
| 409 `sync_events_busy` | 同一任务与规则仍有待处理或重试中的记录，整个删除请求不执行 |
| 422 `sync_target_check_failed` | 连接或最小权限检查未通过，详情含逐项结果及修复建议 |
| 422 `sync_rule_invalid` | 草稿校验失败，详情含位置、错误与警告 |
| 422 `sync_backfill_too_large` | 超过运行设置中的补数最大天数或任务数 |
| 422 `sync_runtime_invalid` | 运行设置无效，包括语句超时大于任务超时 |

## 同步数据查询接口导航（FR-ENTRY-016～027）

- 独立查询服务：`POST /api/integration/v1/query`，Header 为 `appid`、`appSecret`，JSON 请求及嵌套响应见 `openapi-integration.json`；`GET /api/integration/v1/openapi.json` 提供运行时契约，`GET /api/integration/healthz` 提供健康检查。
- 规则发布与配置：`POST /api/v1/admin/sync/rules/{id}/publish`、`GET/PUT /api/v1/admin/sync/rules/{id}/query-config`；规则列表支持 `api_published` 筛选，返回稳定 `rule_code`。
- 接入应用：`GET/POST /api/v1/admin/integration/apps`、`GET/PUT /apps/{id}`、`POST /apps/{id}/status`、`POST /apps/{id}/rotate`（后三者同样以前述 integration 为前缀）。管理员响应包含完整密钥并禁止缓存，普通客户会话不获授权。
- 监控与设置：`GET /api/v1/admin/integration/logs`、`GET /api/v1/admin/integration/monitor`、`GET/PUT /api/v1/admin/integration/settings/runtime`。
- 同步库输入支持可选的独立 `reader_username`/`reader_password`；未配置或用户名与写入账号相同时，查询复用写入凭据的只读会话，发布不要求第二套账号。输出只报告只读账号与配置状态，不返回数据库口令。完整管理 DTO、错误和修订字段见 `openapi.json`。

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 2.11.0 | 2026-12-30 | Product Engineering | `invoice-receipt-dashboards`：增加 Dashboard、付款、往来方、组织税号与模板报表映射接口导航 |
| 2.10.0 | 2026-12-24 | Product Engineering | 增加自动续费关系、发票、显式同步与客户门户接口导航（ADR-015），字段契约由 OpenAPI 生成 |
| 2.9.0 | 2026-12-10 | Product Engineering | 增加 Stripe 一次性支付客户、后台与独立通知接口导航，契约仍由 OpenAPI 生成 |
| 2.8.0 | 2026-12-06 | Product Engineering | 同步库只读账号为可选，未另配时复用写入账号的只读会话 |
| 2.7.0 | 2026-12-05 | Product Engineering | `sync-query-api`：新增独立查询契约与发布、查询配置、接入应用、监控、运行设置导航 |
| 2.6.0 | 2026-12-04 | Product Engineering | `sync-rule-delete-tenant-select`：新增删除规则与 `DELETING` 状态、`sync_rule_deleting`；规则返回租户信息，复制可改租户 |
| 2.5.0 | 2026-12-03 | Product Engineering | `result-sync-db`：新增平台管理员同步库、运行设置、规则、样例、回滚试运行、记录删除/重试、补数与概览契约；本页仅提供接口导航 |
| 2.4.0 | 2026-11-13 | Product Engineering | `customer-email-login`：`openapi.json` 新增邮箱验证码发送（`POST /api/v1/auth/email-code`，用途 `login` / `reset`）、邮箱密码登录（`POST /api/v1/auth/password`）、邮箱验证码登录（`POST /api/v1/auth/email-login`）与重置密码（`POST /api/v1/auth/password-reset`）；注册（`POST /api/v1/me/registration`）增加必填 `password` |
| 2.3.0 | 2026-11-12 | Product Engineering | `admin-impersonate-user`：`openapi.json` 新增管理端签发代登录链接（`POST /api/v1/admin/users/{user_id}/impersonation` → `{url, expires_in}`）与 web-pc 兑换（`POST /api/v1/auth/impersonation`）；`MeResponse` 增加 `impersonated` |
| 2.2.0 | 2026-11-11 | Product Engineering | `template-report-management`：`openapi.json` 新增客户报表（`/api/v1/reports`：目录、草稿、预览、发布/撤回、查询 `/data`、CSV `/csv`）、LINE 用 60 秒 CSV 下载票据（`/api/v1/reports/{report_id}/csv/ticket` → `/api/v1/report-downloads/{token}`）与管理端报表配置（`/api/v1/admin/reports`）；报表详情含所引用模板的数据来源 `sources` |
| 2.1.0 | 2026-11-07 | Product Engineering | `review-flow`：`openapi.json` 新增复核设置（`/api/v1/review-settings`）、复核队列与决定（`/api/v1/reviews`）、修改记录（`/api/v1/ocr/jobs/{job_id}/changes`），结果与任务增加复核状态 |
| 2.0.0 | 2026-11-03 | Product Engineering | 改为说明页：契约以后端导出的 `openapi.json` 为唯一来源（B-1 `rebuild-skeleton`）；v1 内容见 tag `legacy-v1` |
