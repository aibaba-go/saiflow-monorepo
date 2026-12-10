# Stripe 一次性在线支付 Implementation Plan

> **For agentic workers:** Use `executing-plans` in the main session; implement task-by-task with TDD. Do not create a second task document.

**Goal:** PC 和 LINE Mini 按所选周期价格分流：已设价走 Stripe 一次性付款，未设价才走后台审批。

**Architecture:** 共用后端按周期价格校验申请与支付；前端复用现有套餐、申请、订单接口。Stripe 继续使用同一个回跳地址，LINE Mini 从该页接收 Checkout Session ID，结果查询仍按当前租户鉴权、只读，不参与开通。

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async, PostgreSQL, Alembic, Stripe Python SDK, React 18, TypeScript, Ant Design, shadcn/ui, LIFF, Vitest, pytest。

**Spec:** [proposal](proposal.md)、[payments](specs/payments/spec.md)、[billing](specs/billing/spec.md)、[web-pc](specs/web-pc/spec.md)、[line-mini](specs/line-mini/spec.md)、[web-admin](specs/web-admin/spec.md)。

## Global Constraints

- FR-SYS-173～187、FR-SYS-012/030/032/034/053；STD-005/006。PC、LINE Mini 客户支付同规则；不引入自动续费或自动扣款。
- 只新增 `STRIPE_SECRET_KEY`、`STRIPE_WEBHOOK_SECRET`；不新增 `STRIPE_MODE`。两项凭据仅 API 服务接收，使用 SecretStr，不写日志。
- 正式链接必须 THB 且金额等于套餐价格；测试链接允许共用且金额、币种不限。金额以最小货币单位的整数保存，不用浮点数计算。
- 只允许一项、数量固定 1 的一次性链接；可替换或清除。订单保存快照，替换配置不改变旧订单。
- 有效期内只允许同档在线续费；没有待审批申请；游客不能支付；组织 owner 或 PLAN_APPLY 成员可以支付及查看记录。
- 订单引用使用 `secrets.token_urlsafe(24)`，不得包含 PII。多个待支付订单允许；24 小时未付款显示过期，但迟到成功通知仍可处理。
- 开通只允许已验签通知或 admin 重新核对；必须从 Stripe 再读 Session 并核对 reference、link、amount、currency、livemode。
- 退款、争议及核对不符只转人工处理；已存在订阅保持不变。已开通订单不因迟到失败或过期通知改变。
- 结果页路径 `/billing/return?session_id={CHECKOUT_SESSION_ID}`；通知路径 `/api/v1/payments/stripe/webhook`，独立 router，不依赖客户/后台会话与 CSRF。
- 临时输出只放仓库根 `temp/`；Python 命令工作目录为 `services/api/`；保留无关工作区改动，不修改 legacy。
- 保持 develop，不创建功能分支；未经另行授权不提交、推送、部署或归档。

## Review Focus

- 同一链接多次打开产生多个 Session：订单锁及 subscription_id 防重复；不同 Session 的重复付款转人工处理，不覆盖原付款标识（Task 4）。
- 乱序及并发通知、返回页先于通知：通知唯一键、独立持久化、锁序一致；只读查询不激活（Tasks 4/5）。
- Payment Link 额外费用、可变数量或多项导致实际金额变化：禁止可变数量/非一次性配置，开通前逐项核对金额，不相信前端或通知载荷（Tasks 1/2/4）。
- 租户切换与会话过期：支付列表缓存包含 tenant_id，结果查询跨租户 404，登录后保留完整结果 URL（Tasks 5/6）。
- 已标记处理后重试及退款：resolved 不自动重开，退款订阅不回收，admin 再核对不能绕过原快照（Tasks 4/5/7）。

## Data and API Decisions

### Entities

- `PaymentLink` (`payment_links`): 复合键 plan_code/period；url、stripe_link_id、amount（最小单位 bigint）、currency、livemode、return_url_ok、updated_at。
- `PaymentOrder` (`payment_orders`): bigint id；随机 reference 唯一且可空（无订单付款）；tenant_id、applicant_user_id、plan_code、period 可空以容纳未知付款；link_id/url 快照、amount/currency/livemode、status；stripe_session_id 唯一且可空、payment_intent_id（非唯一）、subscription_id 唯一且可空；reason、resolution_note、resolved_by_admin_id；created_at/paid_at/activated_at/resolved_at。
- `StripeEvent` (`stripe_events`): Stripe event id 主键、type、最小处理载荷 JSONB（Session/PaymentIntent 标识，不保存客户邮箱、卡信息或完整通知）、processed_at、error_code。失败码只保存固定值，不保存异常内容。
- Migration `0030_stripe_payments.py`, parent `0029`；扩展 subscriptions_source 的 `online_payment`，不修改历史 migration。
- 不在 Subscription 上另加循环外键：订单以唯一 subscription_id 关联订阅。`set_subscription(..., admin_id: int | None)`：online_payment 使用 system audit；其他调用保持 admin。

### Interfaces

- `StripeGateway`: `find_link(url: str) -> dict`（账户内分页列出 Payment Links，精确匹配 URL，不从 URL 猜 Stripe ID）；`retrieve_session(session_id: str) -> dict`；`find_sessions(reference: str, link_id: str) -> list[dict]`（admin 补查未绑定 Session）；`verify_event(payload: bytes, signature: str, secret: str) -> dict`。
- `payment_link_service.configure(db, gateway, admin_id, code, period, url, web_pc_origin) -> PaymentLink | None`；`list_config(db, settings) -> dict`；`availability(db, ctx, configured: bool) -> list[dict]`。
- `payment_order_service.create(db, ctx, gateway, code, period) -> tuple[PaymentOrder, str]`；`list_for_tenant(db, ctx) -> list[PaymentOrder]`；`by_session(db, ctx, gateway, session_id) -> PaymentOrder`（只查找并返回，不改变状态或 Session 绑定）；`serialize(db, order) -> dict`。
- `payment_webhook_service.receive(db, gateway, event) -> None`：先 commit 最小通知，再处理；失败不设置 processed_at，返回可重试错误；`reconcile(db, session, event_type) -> PaymentOrder | None`：接收已从 Stripe 重读的字典，事务内检查、开通、audit；`recheck(db, gateway, admin_id, order_id)`；`resolve(db, admin_id, order_id, note)`。
- 支付状态：`pending`, `confirming`, `activated`, `failed`, `expired`, `needs_attention`, `resolved`；原因用固定代码并由前端翻译。
- GET `/api/v1/billing/plans` 保持目录对游客可读，新增默认空 `payments`（按当前租户）。GET `/billing/usage` 新增默认空 `payments`。`PaymentOption` 含 plan_code/period/amount/currency/livemode。
- 客户接口：POST `/api/v1/billing/payments`（201，order + payment_url）；GET 同路径（订单列表）；GET `/api/v1/billing/payments/result?session_id=...`。
- 后台接口：GET `/api/v1/admin/payment-links`（configured 与 key-presence、links）；PUT `/api/v1/admin/plans/{code}/payment-links/{period}`（url 可清空）；GET `/api/v1/admin/payment-orders?status=...`；POST `/api/v1/admin/payment-orders/{id}/recheck`；POST `/api/v1/admin/payment-orders/{id}/resolve`（note 必填）。
- HTTP：401/403 会话与权限；404 不可见；400 指向 url/plan_code/period/note；409 payment_unavailable；503 payments_not_configured 或 payments_unavailable。配置错误额外固定代码 payment_link_invalid/payment_link_not_one_time/payment_link_amount_mismatch，保持字段提示。

---

### Task 1: Stripe adapter and configuration (FR-SYS-182, 173)

**Files:** Create `services/api/app/integrations/stripe.py`, `services/api/tests/unit/test_stripe_gateway.py`; Modify `services/api/app/config.py`, `services/api/pyproject.toml`, `services/api/uv.lock`, `scripts/deploy/env.example`, `scripts/deploy/compose.yaml`, `services/api/app/dependencies.py`.

**Interfaces:** Produces StripeGateway and `get_stripe_gateway(request)`; missing either key answers 503. SDK HTTP is async; credentials are per-client, never global stripe.api_key.

- [x] Write failing tests: test_missing_keys (`503/payments_not_configured`), test_signed_event (HMAC signature, invalid/stale signature rejected), test_link_exact_url (pagination and returned line items), test_unavailable (SDK timeout -> sanitized 503). Assert the provided test link URL is supported without guessing a `plink_` ID.
- [x] Run `python -m pytest tests/unit/test_stripe_gateway.py -q`, expect missing adapter failure.
- [x] Add SDK dependency and minimal gateway, SecretStr settings, injected client, API-only compose variables; fixed host Stripe API only, never fetch user-entered URLs.
- [x] Run tests and Ruff on changed Python files; verify secrets remain masked and no STRIPE_MODE exists.

### Task 2: Payment links and migration (FR-SYS-173/174, 182)

**Files:** Create `services/api/app/models/payment.py`, `services/api/alembic/versions/0030_stripe_payments.py`, `services/api/app/repositories/payment_repo.py`, `services/api/app/services/payment_link_service.py`, `services/api/app/schemas/payment.py`, `services/api/tests/integration/test_payment_links.py`, `services/api/tests/integration/fake_stripe.py`; Modify model exports, billing Subscription source/schema, integration migration tests.

**Interfaces:** Produces entities, configure/list_config, repository row-lock lookup, PaymentLinkOut/PaymentOption DTOs. FakeStripeGateway has in-memory links/sessions/events and optional fail_with.

- [x] Write failing tests: shared 2000 USD test link saves Kinder year/Starter month/year; live 59900 THB saves Starter month but rejects year and unset price; inactive/recurring/multi-item/adjustable quantity refused; replace/clear audit; default confirmation page saves with return_url_ok=false; customer cannot configure.
- [x] Run `python -m pytest tests/integration/test_payment_links.py -q`, expect missing tables/service (requires guarded isolated TEST_DB_*).
- [x] Implement tables/0030 migration, repositories, configuration/validation with integer minor units, Stripe metadata and immutable old-order snapshots. Preserve grants and downgrade ordering; don't downgrade while online-payment subscriptions exist.
- [x] Run link tests, schema test and migration head tests. `python -m alembic upgrade head --sql` 已实测被仓库 env 拒绝；不新增离线能力，改以受 guard 保护的本地真实迁移、约束与 roundtrip 验证，裁决见 verification.md。

### Task 3: Availability and order creation (FR-SYS-175/176/180)

**Files:** Create `services/api/app/services/payment_order_service.py`, `services/api/tests/integration/test_payment_orders.py`; Modify `payment_link_service.py`, `payment_repo.py`, `schemas/payment.py`.

**Interfaces:** Produces create, list_for_tenant, by_session, serialize; order URL uses urllib parsing to replace client_reference_id without duplicate query values.

- [x] Write failing tests: no-sub org creates 201 pending with random reference; personal only Kinder; owner/PLAN_APPLY permission; guest 401; pending application and active upgrade 409; changed live price 409; unavailable gateway 503 with zero orders; replace link affects new orders only; 25h pending displays expired; cross-tenant Session lookup 404 without activation.
- [x] Run `python -m pytest tests/integration/test_payment_orders.py -q`, expect missing service.
- [x] Implement eligibility and Stripe re-read, tenant lock before final rule check, persist snapshot and user audit, expiry in serialization; read Session fallback only finds local reference and never binds/activates.
- [x] Run order tests and existing billing application/subscription suites; both catalog and usage include the same eligible options, and no key configured yields empty options.

### Task 4: Verified notification and activation (FR-SYS-177～179, 012/034)

**Files:** Create `services/api/app/services/payment_webhook_service.py`, `services/api/tests/integration/test_payment_webhooks.py`; Modify subscription_service and payment_repo.

**Interfaces:** Produces receive/reconcile; subscription setter accepts nullable admin_id only for system online-payment audit. 通知先持久化并锁定事件，再读取 Stripe；reconcile 按 Session、订单、租户、审计顺序加锁。重查逐 Session 提交避免跨会话持锁死锁。

- [x] Write failing tests: valid paid Session activates Starter month from now; active renewal starts at last queued end; expired personal Kinder year gives one year; duplicate event + distinct success event create one period; concurrent success/recheck one period; payload says paid but Stripe says unpaid => confirming; async failure/expiry and late expiry after activation; all mismatches => needs_attention; unknown reference => tenantless payment; refund/partial refund/dispute leave subscription; different paid Session same reference flagged separately; resolved retry does not activate.
- [x] Run `python -m pytest tests/integration/test_payment_webhooks.py -q`, expect absent processor.
- [x] Implement minimal event projection, durable receipt commit, event dedupe/lock, Stripe re-read, snapshot match, paid-only activation in one processing transaction with tenant lock；失败整体回滚订阅/订单/审计，独立提交的收据保留, fixed reason codes and system audit. Keep failed receipt retryable; never swallow storage errors or return 200 before receipt persistence. Retried matching session must not overwrite original refund reason.
- [x] Run webhook tests plus billing audit/subscription regressions; inject processing failure after receipt and assert receipt survives, no subscription before successful retry. Verify signature invalid requests create zero events.

### Task 5: HTTP contract and admin recovery (FR-SYS-180/181/182)

**Files:** Create `services/api/app/routers/payments.py`, `services/api/app/routers/admin_payments.py`; HTTP 测试归并到 `test_payment_links.py`、`test_payment_orders.py`、`test_payment_webhooks.py`。Modify main router registration, billing router/schema; generate `docs/30-design/openapi.json`, `packages/api-client/src/generated/schema.ts` using existing scripts；API-Spec.md 只更新导航，见 verification.md 裁决。

**Interfaces:** Produces routes listed above; webhook separate from cookie-authenticated routers. Admin recheck discovers sessions by link and reference when no session is bound, ignores unpaid sessions, refuses ambiguous paid sessions via manual handling.

- [x] Write failing tests: webhook valid without login/CSRF; invalid signature 400; absent settings 503; customer/admin writes require CSRF; status filters newest first; customer admin calls denied; admin recheck twice one subscription; note required and resolve never changes subscription; cross-tenant and permission 404/403; config response shows key-presence only.
- [x] HTTP 验证随 `python -m pytest tests/integration/test_payment*.py -q` 执行；权限/CSRF/状态过滤/客户与后台路由均在三份支付集成测试中覆盖，见 verification.md 裁决。
- [x] Implement routes as thin adapters, response DTOs, admin reconciliation/resolution audit; do not return random references or failure payloads to unrelated tenants. Validate Session query input at HTTP boundary.
- [x] Run payment suites and `pnpm generate:api-client` from repository root; run generated client lint; API-Spec generation uses its existing generator rather than a second hand-written contract.

### Task 6: Customer UI (FR-SYS-183～185)

**Files:** Create `apps/web-pc/src/billing/payments.ts`, `apps/web-pc/src/billing/PaymentHistory.tsx`, `apps/web-pc/src/billing/PayDialog.tsx`, `apps/web-pc/src/pages/PaymentReturnPage.tsx`, `apps/web-pc/src/pages/payments.test.tsx`; Modify PlansPage, App routes, i18n en/th/zh.

**Interfaces:** Consumes generated PaymentOption/PaymentOrderOut; produces tenant-keyed history and result queries, `PayDialog({option,onClose})`. Display currency from Stripe integer amount; use Intl.NumberFormat with currency-specific minor digits.

- [x] Write failing Vitest tests: Starter month/year buttons, no Intermediate link; test badge/amount in confirm; one create call while waiting, sanitized failure stays on page; no permission/pending application hides buttons; history activated expiry and manual message; result pending -> activated; 60-second timeout; failed/expired; unknown Session; full login next URL; cache isolation on tenant switch.
- [x] Run `pnpm --filter @saiflow/web-pc test -- src/pages/payments.test.tsx`, expect missing UI.
- [x] Implement within existing shell; preserve offline application dialog/cards/expiry alert; result query polls every 2 seconds for at most 60 seconds, no activation POST. Use window.location.assign only on successful server response; all copy localized.
- [x] Run new tests, existing billing/auth tests, full web-pc lint/build; verify en/th/zh key parity.

### Task 7: Admin UI (FR-SYS-186/187)

**Files:** Create `apps/web-admin/src/services/payments.ts`, `apps/web-admin/src/pages/PaymentOrdersPage.tsx`, `apps/web-admin/src/components/PaymentLinkDialog.tsx`, `apps/web-admin/src/pages/payments.test.tsx`; Modify PlansPage, App, AdminLayout, i18n en/zh.

**Interfaces:** Consumes generated admin payment APIs; separate link editor so existing quota/price updates remain independently atomic; payment order row links to `/tenants/:id/billing` only when tenant exists.

- [x] Write failing tests: Stripe unconfigured disables only link editor; shared test link saves after confirmation; not-one-time error below link field and old config retained; warning shown after save; status filter; tenantless row; recheck refresh; resolve requires note and confirmation; subscription source online_payment translated.
- [x] Run `pnpm --filter @saiflow/web-admin test -- src/pages/payments.test.tsx`, expect missing UI.
- [x] Implement link-status columns/editor, payment-orders menu/route/table/recheck/resolve, English and Chinese fixed reason/status labels; no secret entry or echo in UI.
- [x] Run payment/catalog/layout tests and full web-admin lint/build; generated subscription source union stays compatible with LINE Mini build.

### Task 8: Product docs and final verification

**Files:** Modify `docs/10-product/PRD-SaiFlow.md`, `Vision-Scope.md`, `Glossary.md`, `User-Manual.md`, `docs/30-design/Data-Model.md`, `docs/deployment/README.md`; Create `docs/30-design/adr/ADR-014-stripe-one-time-payments.md`, change `verification.md`.

**Interfaces:** Product documentation records durable scope/entities/security; verification maps every new AC to test/evidence or an explicit uncovered boundary.

- [x] Update existing product sections and version history without overwriting user's in-progress manual/deployment edits. Document two key names, one-time link requirements, exact webhook events/return placeholder, shared test-link behavior, admin manual handling; never include real secrets.
- [x] Run `openspec validate stripe-one-time-payment --strict`, backend Ruff/unit/integration payment and billing regressions, frontend full tests/lint/build including LINE Mini/API client. Record skipped integration tests honestly if no isolated DB can be used.
- [x] Start local dev servers and exercise customer confirmation/history/result and admin configure/filter/recheck/resolve with browser tools and controlled fixtures. No live charge, no third-party secret upload. Store screenshots/logs in root temp, report boundary vs real Stripe TEST delivery.
- [x] Self-review security/concurrency/spec coverage; record exact commands/results/remaining live TEST checks in verification.md. 作者自审与证据已记录，独立代理被配置禁用；最终后端全量 2,326、前端全量 1,249 项通过，首次环境错误及第二次监控测试竞态均保留记录，真实 Stripe TEST 联调仍待授权。Do not claim complete if a required flow is unimplemented or untested; no commit/deploy without explicit authorization.

## Follow-up: PC 与 LINE Mini 按周期分流

### Task 9: 服务器禁止错误路径（FR-SYS-032/175/176）

**Files:** `services/api/app/services/{plan_application_service,payment_link_service,payment_order_service,plan_service}.py`；测试 `services/api/tests/integration/{test_billing_applications,test_billing_audit,test_payment_orders,test_payment_links}.py`。

- [x] 先加 `test_priced_period_cannot_create_application`：Kinder 年付有价提交返回 409 `plan_period_priced`，申请列表为空；月付未设价返回 201 pending。零价同样返回 409。加 `test_unpriced_period_cannot_create_payment_with_test_link`：周期清除价格后仍可保留已保存的测试链接，目录和用量不列选项，创建订单返回 409 `payment_unavailable`，无订单。
- [x] 在 `services/api/` 运行上述新增用例，确认旧逻辑分别错误地产生申请或支付选项/订单。原有申请/审批/审计测试改用未设价周期；先提交后设价的申请仍可批准，跨档测试使用已设价且配有测试链接的目标档位，待审批测试使用未设价周期创建申请。
- [x] `plan_service.price_for_period(plan: Plan, period: str) -> Decimal | None` 复用统一的月/年价格选择。申请先保持权鉴与参数、档位校验，再对已设价拒绝；在线选项过滤未设价，建单在原有查 Stripe 前和刷新 Plan 后都检查所选周期有价。测试链接保存规则、订单接口路径、回调、已有申请和数据库结构不变。
- [x] 用隔离 PostgreSQL 运行四个集成模块及 `test_payment_webhooks.py`（50 项通过）。
- [x] 核对本次后端全量测试的最终结果：隔离 PostgreSQL 环境 2328 项通过，退出码 0。

### Task 10: 双端套餐选择与历史（FR-SYS-183/184、FR-SYS-053）

**Files:** `apps/web-pc/src/pages/{PlansPage.tsx,payments.test.tsx,billing.test.tsx}`、`apps/web-pc/src/billing/PayDialog.tsx`；`apps/line-mini/src/features/billing/{PlansPage.tsx,billing.test.tsx}` 及 LINE 支付交互/记录组件；两端 `i18n/{en,th,zh}.ts`。

- [x] 双端新增并运行回归：有价的月／年分别只发对应 `{plan_code, period}` 的订单请求；月有价年无价和相反配置均只允许其中未设价的周期申请；旧目录缓存仍带未设价的测试链接时也只申请；有价无链接或者支付 API 返回 409 时不发申请、不显示申请收到。测试金额用 USD 20 和测试标记，成功 URL 指向本地模拟收银台。PC 支付挂起时不重复提交；LINE 切换租户不展示旧确认或支付记录。
- [x] 卡片只提供一个开通／续费入口。周期确认时依据目录中的 `monthly_price`/`yearly_price` 是否为 `null` 分流；有价时才读取该周期的 `payments` 选项。有价无选项显示阻断提示；有选项显示 Stripe 金额与币种及测试标记，调用现有订单 API 后跳转返回的 `payment_url`。PC 当前窗口跳转；LINE 内用现有 `authLiff().openWindow` 打开系统浏览器，普通浏览器当前窗口跳转。发起失败留在套餐流程，不转申请；收到提示只在未设价申请成功时显示。目录、确认和历史按当前租户隔离；待审批与权限限制继续生效。LINE 套餐页支付记录复用现有列表 API，显示与 PC 一致的状态和有效期。
- [x] 两端 Vitest 定向通过：PC 套餐与付款 29 项；LINE 套餐、登录与共享对话框 68 项。

### Task 11: 共同回跳、登录与验收（FR-SYS-185、FR-SYS-053）

**Files:** `apps/web-pc/src/pages/{PaymentReturnPage.tsx,payments.test.tsx}`；`apps/line-mini/src/App.tsx`、`apps/line-mini/src/features/auth/{session.ts,auth.test.tsx}`、LINE 支付结果页面与测试；`docs/30-design/adr/ADR-014-stripe-one-time-payments.md`、`docs/10-product/{PRD-SaiFlow.md,Glossary.md}`、`verification.md`。

- [x] 测试 PC 未登录时显示 LINE Mini 回跳和 PC 登录入口，两者保留相同 Session ID，不查询未认证的订单数据；LINE 访客登录继续查询同一 Session；切换租户不复用结果，非本租户 404。验证待确认轮询到已开通、PC 60 秒停止轮询以及结果页从不发激活或建单请求。
- [x] PC 回跳地址保持原样；有 LIFF 配置和有效 Session ID 时用固定的 LIFF 地址携带编码后的 `payment_session`，不携带认证凭据或指定租户。LINE 启动读取该参数并导航到 `#/billing/return?session_id=…`；复用 LINE 登录的返回地址和现有订单结果查询。成功时刷新该租户的用量和历史；如选错工作空间，引导回去切换，不自动跨租户查询。PC 和 LINE 都保持只读回跳。更新 ADR/产品边界与版本记录。
- [x] OpenSpec 严格校验、全工作区前端测试与 lint、三应用 TypeScript 与 Vite 构建通过；PC 和 LINE 开发服务用本地模拟验证有价支付、无价申请、不可支付及回跳。真实 LINE iOS/Android 与真实 Stripe 验收单列在 `verification.md`。未提交、推送、发布、归档或调整 TEST 已有申请。

## Checkpoints and Execution

负责人已确认 proposal/spec 与三项默认决定，并要求继续实施；本计划按上述边界主会话连续执行，不重复询问普通实现细节。付款金额变化、权限扩张、自动撤销订阅或新增收费行为均不属于此授权。最终交付后提交/推送/TEST 部署另行授权，生产另行授权。

## Self-review

FR-SYS-173/174 => Tasks 1/2；175/176 => Task 3；177/178/179 => Task 4；180/181/182 => Tasks 1/3/5；183/184/185 => Task 6；186/187 => Task 7；012/030/034 => Tasks 2/4/8。五项 Review Focus 均有对应测试。API/DTO/状态名称统一，未知付款不猜测租户，不从客户返回页激活订阅。
