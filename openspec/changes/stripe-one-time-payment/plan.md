# Stripe 一次性在线支付 Implementation Plan

> **For agentic workers:** Use `executing-plans` in the main session; implement task-by-task with TDD. Do not create a second task document.

**Goal:** 保留 PC/LINE 按周期价格分流，并增加管理员安全取消未付款订单：客户退出等待、回套餐重试，原订阅与用量不变。

**Architecture:** 共用后端按周期价格校验申请与支付，Stripe 保持同一个回跳地址，两端结果查询仍按当前租户鉴权且只读。取消在现有支付服务内核对全部关联 Stripe 会话并关闭开放会话，以订单行锁串行化最终状态；持久取消标记阻止迟到付款自动开通。后台复用确认按钮，PC/LINE 将已取消视为终态，不新增自动建单或申请行为。

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy async, PostgreSQL, Alembic, Stripe Python SDK, React 18, TypeScript, Ant Design, shadcn/ui, LIFF, Vitest, pytest。

**Spec:** [proposal](proposal.md)、[payments](specs/payments/spec.md)、[billing](specs/billing/spec.md)、[web-pc](specs/web-pc/spec.md)、[line-mini](specs/line-mini/spec.md)、[web-admin](specs/web-admin/spec.md)。

## Global Constraints

- FR-SYS-173～187、FR-SYS-012/030/032/034/053；STD-005/006。PC、LINE Mini 客户支付同规则；不引入自动续费或自动扣款。
- 只新增 `STRIPE_SECRET_KEY`、`STRIPE_WEBHOOK_SECRET`；不新增 `STRIPE_MODE`。两项凭据仅 API 服务接收，使用 SecretStr，不写日志。
- 正式链接必须 THB 且金额等于套餐价格；测试链接允许共用且金额、币种不限。金额以最小货币单位的整数保存，不用浮点数计算。
- 只允许一项、数量固定 1 的一次性链接；可替换或清除。订单保存快照，替换配置不改变旧订单。
- 有效期内只允许同档在线续费；没有待审批申请；游客不能支付；组织 owner 或 PLAN_APPLY 成员可以支付及查看记录。
- 订单引用使用 `secrets.token_urlsafe(24)`，不得包含 PII。多个待支付订单允许；24 小时未付款显示过期，但已取消不转过期；未取消订单的迟到成功通知仍可处理。
- 取消只由独立平台 admin 发起；必须先核对全部关联 Stripe 会话，确认未付款、非处理中且全部开放会话关闭成功。不物理删除订单、不停用共用 Payment Link，不改变订阅、到期日、配额、免费额度、已用次数或识别预占。
- 已付款、已开通、已处理及无法确认安全的订单不强制取消。部分关闭失败不报成功，保留可追溯关闭结果；已成功取消幂等，首次时间/admin 不覆盖。取消后付款转人工，不自动开通，即使此前已转人工或标记处理也不丢失取消标记。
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
- 支付状态：`pending`, `confirming`, `activated`, `failed`, `expired`, `cancelled`, `needs_attention`, `resolved`；`cancelled` 由取消增量实现，原因用固定代码并由前端翻译。
- GET `/api/v1/billing/plans` 保持目录对游客可读，新增默认空 `payments`（按当前租户）。GET `/billing/usage` 新增默认空 `payments`。`PaymentOption` 含 plan_code/period/amount/currency/livemode。
- 客户接口：POST `/api/v1/billing/payments`（201，order + payment_url）；GET 同路径（订单列表）；GET `/api/v1/billing/payments/result?session_id=...`。
- 后台接口：GET `/api/v1/admin/payment-links`（configured 与 key-presence、links）；PUT `/api/v1/admin/plans/{code}/payment-links/{period}`（url 可清空）；GET `/api/v1/admin/payment-orders?status=...`；POST `/api/v1/admin/payment-orders/{id}/recheck`；POST `/api/v1/admin/payment-orders/{id}/resolve`（note 必填）。
- HTTP：401/403 会话与权限；404 不可见；400 指向 url/plan_code/period/note；409 payment_unavailable；503 payments_not_configured 或 payments_unavailable。配置错误额外固定代码 payment_link_invalid/payment_link_not_one_time/payment_link_amount_mismatch，保持字段提示。

### Cancellation increment — 实施取舍，待计划审阅

以下是按已确认规格确定的实现取舍，不表示取消代码已完成；Tasks 1–11 保留历史，取消只由 Tasks 12–16 实现。

- 新增 `0031_payment_cancellation.py`，revision `0031`、down_revision `0030`；不修改已经交付的 `0030_stripe_payments.py`。扩展 `payment_orders_status` 为既有七项加 `cancelled`。
- `PaymentOrder` 新增可空 UTC 时间 `cancelled_at`、可空 admin 外键 `cancelled_by_admin_id`；新增内部 JSONB `closed_session_ids: list[str]`，非空、默认空数组，只存已确认关闭的 Session ID，不存凭据或完整 Stripe 对象。升级保留旧订单和订阅；降级若存在取消时间、操作者或非空关闭记录则拒绝，避免取消转人工/已处理后的证据丢失。
- `PaymentOrderOut` 增加 `cancelled_at: datetime | None = None`；新增 `AdminPaymentOrderOut(PaymentOrderOut)`，增加 `cancelled_by_admin_id: int | None = None`。`payment_order_service.serialize(db: AsyncSession, order: PaymentOrder, *, admin: bool = False) -> dict`：客户排除 admin ID 和内部关闭记录；后台显式包含 admin ID。随机 reference、link_url 和既有内部字段仍不回传。
- 新增 `StripeGateway.expire_session(session_id: str) -> dict`，调用已安装 SDK 的 `client.v1.checkout.sessions.expire_async(session_id)`，仅关闭单个 Checkout Session。返回后仍重读确认；`InvalidRequestError` 不当作已关闭，服务重读判定竞态；其他 Stripe 错误沿用脱敏 `503/payments_unavailable`。
- 新增 `payment_webhook_service.cancel(db: AsyncSession, gateway: StripeGateway, admin_id: int, order_id: int) -> PaymentOrder`；POST `/api/v1/admin/payment-orders/{order_id}/cancel`，operation_id `adminCancelPayment`，无必填 body/note，200 `AdminPaymentOrderOut`。沿用 `get_admin`、CSRF 和 `get_stripe_gateway`；缺任一密钥先返回 `503/payments_not_configured`，不能本地绕过。
- 后台 list/recheck/resolve/cancel 均返回 admin DTO；客户建单、列表与结果仍返回客户 DTO。状态联合统一加入 `cancelled`，迟到付款原因使用固定 `cancelled_payment`，中文为“取消后付款”。契约经既有脚本生成，不手改生成 TS。
- 取消错误：`409/payment_cancel_not_allowed`（已知付款、开通、已处理、取消后已转人工等不可取消状态）；`409/payment_cancel_processing`（Stripe PaymentIntent processing）；`409/payment_cancel_unconfirmed`（身份/付款状态不明、关闭竞态未确认、最终发现新开放会话）。SDK 网络/服务错误仍为 `503/payments_unavailable`；本地订单不存在仍 404。错误码与后台 en/zh 文案一一对应，不复用只适合“标记已处理”的 `payment_not_actionable`。

**安全判定与事务顺序：**

1. 锁定并刷新订单行，拒绝 `paid_at`、`subscription_id`、activated/resolved 或缺 reference/link 快照的记录；已成功取消且仍为 cancelled 返回首次结果，不再关闭或重复成功审计。已转人工/已处理但 `cancelled_at` 存在时不重新取消。
2. 以订单的旧 link/reference 分页发现 Session，与本地绑定 Session 做并集、按 ID 去重并重读全部；不是只查当前链接配置或本地第一条。检查 reference/link/mode/livemode 身份，不把失配会话当作“无会话”。任何 paid、no_payment_required、PaymentIntent succeeded/requires_capture 都不取消；processing 明确拒绝。
3. unpaid 且 open/expired、PaymentIntent 明确为空，或展开后的状态为 requires_payment_method/requires_confirmation/requires_action/canceled，才确认未付款且非处理中；complete/unpaid 仅在展开 Intent 为 canceled 或 requires_payment_method 时可判定未付款终止。缺失必要字段、仅有 Intent ID 未展开、未知 Session/Intent 状态均拒绝。真实空集合只有在 Stripe 查询成功且无本地绑定会话时才允许取消。
4. 初次核对全部安全后才逐一关闭 open 会话；每次重读确认 expired 且仍未付款，再加入 `closed_session_ids`。InvalidRequest 先重读，若已 expired 且安全可继续；若已付款/处理中/不明则失败。最后重新发现与重读全部关联会话；如出现新 open 会话，本次失败而不是无限循环关闭。
5. 全部确认后写 cancelled、首次时间/admin 和一次 `payment_order.cancel` admin 审计并 commit；已确认部分关闭但后续发生 AppError 时，仅 commit 关闭 ID 和 `payment_order.cancel_failed` failure 审计，然后返回失败，不写取消时间/状态。审计沿用 `AuditEvent` 现有字段，不添加不存在的 metadata 参数。数据库故障不报告成功，事务回滚；重试从 Stripe 的实际状态重建关闭结果。
6. 取消持有订单锁时不调用 `reconcile`、不请求 SESSION/租户锁；支付处理保持 SESSION → 订单 → 租户 → 审计锁序，重查仍逐 Session 提交。取消只取订单 → 审计，不造成反向等待。Stripe 与数据库不能原子提交；最终核对之后旧 URL 新产生的实际付款由持久 `cancelled_at` 转人工，不能宣称共享链接已失效。
7. `reconcile` 在普通状态、退款/快照及开通分支之前检查 `cancelled_at`：未付款直接保留当前取消/人工/处理终态；付款记录 ID/时间，转 `needs_attention/cancelled_payment`，不调用订阅服务。已有 resolved 的同一付款保持已处理，不自动重开；额外实际付款仍独立保留为待人工记录。多个不同已付款 Session 复用现有伴随付款记录模式，唯一 Session 去重、不覆盖已保留付款 ID，伴随记录携带取消标记并禁止自动激活。重复核对不重复状态变化审计；退款/争议不能擦掉取消来源。

**取消增量 Review Focus：**

- 本地 confirming 但 Stripe 未付款/processing/paid：分别成功、拒绝处理中、拒绝付款；单看 unpaid 不足以取消（Task 13）。
- 同链接多会话与关闭竞态：并集含本地绑定会话，任何不安全会话先阻断；部分关闭可追溯、重试重新核对（Task 13）。
- 取消与 webhook/recheck 并发、取消后旧 URL 付款：无死锁，不覆盖已开通；持久标记跨人工/处理状态仍阻止激活（Tasks 12/13）。
- 已取消超过 24 小时、正在轮询或换租户：不变成过期/确认中，PC/LINE 停等待，跨租户 404，回套餐不自动写业务（Tasks 12/15）。
- 取消响应丢失、重复点击、缺凭据：首次取消 metadata/audit 不变，后台不假成功且可重试，缺密钥无 Stripe 写操作（Tasks 13/14）。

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

## Follow-up: 管理员取消未付款订单

Tasks 12–16 已完成本地实施、定向 RED→GREEN、前后端全量和浏览器验证，实际结果与作者自审/真实验收边界见 verification.md。保留 Tasks 1–11 的完成记录，不把以前的发布授权延伸到本增量。每个测试组先 RED，再最小实现，再 GREEN；未新增依赖或另建任务文档。

**本增量 Python 测试命令：** 在 `services/api/` 内执行，`<tests>` 替换为该步骤明确列出的测试路径；不得指向 TEST/VPS 数据库。执行前确认本地隔离 PostgreSQL 可用，不与其他集成套件并发共用数据库。

```bash
NO_PROXY=localhost,127.0.0.1 TEST_DB_HOST=127.0.0.1 TEST_DB_PORT=55449 TEST_DB_NAME=saiflow_test_stripe TEST_DB_USER=postgres TEST_DB_PASSWORD=local-test-placeholder REQUIRE_INTEGRATION=1 .venv/Scripts/python.exe -m pytest -q --tb=short --show-capture=no -p no:cacheprovider <tests>
```

`REQUIRE_INTEGRATION=1` 不绕过 `tests/db_target_guard.py`。临时运行时、日志、截图及打包输出只放根 `temp/`；缺本地数据库或浏览器时报告未验证，不把 skipped 算作通过。

### Task 12: 取消持久状态、迁移与迟到付款保护（FR-SYS-176/178/179/180/034）

**Files:** Modify `services/api/app/models/payment.py`、`services/api/app/schemas/payment.py`、`services/api/app/services/payment_order_service.py`、`services/api/app/services/payment_webhook_service.py`；Create `services/api/alembic/versions/0031_payment_cancellation.py`；Test `services/api/tests/integration/test_migrations.py`、`test_payment_orders.py`、`test_payment_webhooks.py`。

**Interfaces:** Produces `cancelled`、三个内部模型字段、`AdminPaymentOrderOut` 与上节 `serialize(..., admin=False)`；`reconcile/receive/recheck/resolve` 保留现有签名。后续取消接口依赖持久 `cancelled_at`，而不是只依赖 status。

- [x] 写迁移/序列化测试：`test_cancellation_migration_head_and_roundtrip` 断言 head 为 0031，升级保留旧 pending/activated 订单及订阅，cancelled 合法、invalid 状态仍非法；`test_cancellation_migration_refuses_evidence_loss` 覆盖取消、转人工、已处理和只有部分关闭记录的降级拒绝；`test_cancelled_order_does_not_display_expired` 用建立 25 小时的 cancelled 订单断言仍 cancelled、客户不见 admin/内部关闭 ID。原 0030 roundtrip 在 0030 降级前先降 0031、恢复后升 0031；同步 roundtrip 的 head/version 期望统一为 0031。
- [x] 用上述 Python 命令运行 `tests/integration/test_migrations.py tests/integration/test_payment_orders.py`，确认新 head/字段/状态断言 RED，不以拼写或环境错误当作功能失败。
- [x] 最小实现 0031、模型/DTO 和序列化；不修改 0030，不回填虚构取消记录，不改任何 Subscription 或用量数据。
- [x] 重跑两个测试模块，Expected: 新增和原有迁移/订单测试 GREEN，无跳过的必需集成测试。
- [x] 写付款保护测试：`test_cancelled_unpaid_events_remain_terminal` 参数化未付款 completed/async_failed/expired 与 recheck；`test_cancelled_late_paid_is_manual` 参数化 webhook/recheck，断言 cancelled_at/admin 保留、reason 为 cancelled_payment、没有新订阅/用量变化；`test_cancelled_multiple_paid_sessions_preserve_evidence` 两个不同付款 ID 都保留且重复处理不再建记录；`test_resolved_cancelled_payment_never_activates` 同一付款不重开、额外付款独立保留；`test_cancelled_payment_refund_keeps_cancellation_reason` 断言退款/争议不擦掉取消来源。状态变化审计只在首次转人工或新证据时产生。
- [x] 运行 `tests/integration/test_payment_webhooks.py`，Expected: 旧 reconciler 将取消变确认中或激活等新增断言 RED。
- [x] 在 reference/绑定订单解析后加入持久取消保护，普通 snapshot/退款/订阅逻辑之前阻断激活；伴随付款记录按唯一 Session 去重，不误报 reference_mismatch。recheck 对取消来源保留全部相关 Session 的发现，包括本地绑定但不在列表内的 Session；未取消 resolved 保持原行为。
- [x] 重跑 `tests/integration/test_payment_webhooks.py tests/integration/test_payment_orders.py tests/integration/test_billing_audit.py`，Expected: GREEN，原重复付款、退款、通知收据与顺延规则不退化。

### Task 13: Stripe 安全取消服务与后台接口（FR-SYS-181/182/034）

**Files:** Modify `services/api/app/integrations/stripe.py`、`services/api/app/services/payment_webhook_service.py`、`services/api/app/routers/admin_payments.py`、`services/api/tests/integration/fake_stripe.py`、`services/api/tests/unit/test_stripe_gateway.py`；Create `services/api/tests/integration/test_payment_cancellation.py`；Generate `docs/30-design/openapi.json`、`docs/30-design/openapi-integration.json`、`packages/api-client/src/generated/schema.ts`。

**Interfaces:** Consumes Task 12 模型/DTO/serialize；produces `StripeGateway.expire_session(session_id: str) -> dict`、`cancel(db, gateway, admin_id, order_id) -> PaymentOrder` 和 `adminCancelPayment`。后台 list/recheck/resolve 统一 `AdminPaymentOrderOut`、`serialize(..., admin=True)`；客户接口不扩大可见范围。

- [x] 写 SDK 用例 `test_expire_session_uses_checkout_endpoint`、`test_expire_session_failure_is_sanitized`：确认调用单个 checkout.sessions.expire_async，InvalidRequest 固定 409、连接/服务异常固定 503，异常中的 secret-sentinel 不出现在响应；既有扩展 PaymentIntent 的读取测试仍覆盖 retrieve/list。
- [x] 运行 `tests/unit/test_stripe_gateway.py` 观察缺关闭能力的 RED；再最小实现 adapter、重跑同文件至 GREEN。FakeStripeGateway 仅在测试内增加真实形状的 open/expired/complete 与展开 Intent、关闭记录、逐 Session 失败和 asyncio barrier，不在生产加测试开关。
- [x] 写真实 HTTP/数据库取消测试，复用现有 `setup_payment/create_payment`、签名 `notify` 与个人 Kinder fixture；至少包含下表各组，不以 mock 调用次数代替订单/订阅结果断言。

| 测试组 / 固定测试名 | 断言 | 对应 AC |
|---|---|---|
| `test_cancel_unpaid_confirming_preserves_subscription` | Kinder 月付、原订阅余 10 天；open 关闭后 HTTP 200/cancelled，时间/admin 保留；订阅、配额、免费额度、已用次数及预占快照相等 | 181-04、034-04 |
| `test_cancel_without_checkout_session` | Stripe 查询成功空集合、无本地绑定；组织仍无订阅，零关闭调用，共用链接仍可用 | 181-09 |
| `test_cancel_rejects_unsafe_payment` | 参数化 paid、no_payment_required、PI processing/succeeded/requires_capture、未知/未展开 Intent、activated、resolved；固定 409，原状态/订阅不变、不强行关闭 | 181-05 |
| `test_cancel_checks_all_related_sessions` | 本地绑定 + 分页列表并集，含列表遗漏的绑定 Session；任一 paid/processing 先拒绝；全部安全才全部关闭，不修改 Payment Link | 181-08 |
| `test_cancel_failure_preserves_closure_evidence` | list/retrieve/expire 失败、部分成功另一失败；不写 cancelled_at；成功关闭 ID 和失败审计可追溯，重试仍读 Stripe | 181-06 |
| `test_cancel_expiry_race_is_rechecked` | InvalidRequest 后重读：已 expired/unpaid 可继续，已 paid/processing/未知拒绝；最终发现新 open Session 返回失败并保留已关闭证据 | 181-06/08 |
| `test_cancel_is_idempotent` | 响应丢失后重试、不同 admin 重试仍保留首次时间/admin；成功状态变化审计一条，无重复关闭 | 181-07、034-04 |
| `test_cancel_concurrent_webhook_and_recheck` | asyncio barrier 构造两种顺序，限时 gather；付款/开通先提交不被覆盖；取消先成功则后续付款人工，最多一段订阅且无死锁 | 181-10、179-05 |
| `test_cancel_then_new_payment_has_new_reference` | 取消后重新确认创建 201 新订单，reference/payment_url 不同；旧订单不恢复，当前档位/待申请限制仍生效 | 181-04、176-04 |
| `test_cancel_requires_admin_csrf_and_keys` | guest/客户/owner 非后台会话被拒绝、无 CSRF 403；每项缺密钥 503/payments_not_configured；无 Stripe 写操作或业务变化 | 181-03、182-04 |
| `test_cancel_unavailable_and_tenant_visibility` | Stripe 不可用 503/payments_unavailable；取消列表/结果本租户可见，其他租户 404；客户 DTO 无 admin/关闭 ID，后台含 admin | 182-03、180-03 |

- [x] 运行 `tests/integration/test_payment_cancellation.py`，Expected: 尚无 cancel 路由的 404 与预期 200/409/503 不符，构成 RED；确认权限测试真实走现有会话/CSRF，而非直接调用服务绕过依赖。
- [x] 按上节七步安全顺序实现 cancel 与薄路由、DTO 输出；调用外部 API 之前完成本地已付款/开通拒绝，Stripe 全量检查之前不关闭任何会话。失败提交仅保存已经确认关闭的结果与失败审计；返回错误不得顺便 recheck 激活订阅。成功与失败审计只用既有 `AuditEvent` 字段。
- [x] 重跑 `tests/unit/test_stripe_gateway.py tests/integration/test_payment_cancellation.py tests/integration/test_payment_webhooks.py tests/integration/test_payment_orders.py tests/integration/test_billing_audit.py`，Expected: GREEN；核对首次 metadata、多个付款 ID、零取消导致的订阅变更审计。
- [x] 仓库根运行 `pnpm generate:api-client`，再 `pnpm --filter @saiflow/api-client lint`；Expected: 生成 adminCancelPayment/两个输出 DTO/cancelled 联合并通过类型检查，接入专用 OpenAPI 不意外新增后台端点。

### Task 14: 管理后台确认取消、失败重试与取消记录（FR-SYS-187）

**Files:** Modify `apps/web-admin/src/services/payments.ts`、`apps/web-admin/src/pages/PaymentOrdersPage.tsx`、`apps/web-admin/src/pages/payments.test.tsx`、`apps/web-admin/src/i18n/payments.en.ts`、`payments.zh.ts`。复用 `apps/web-admin/src/components/ConfirmButton.tsx`，不改确认框架。

**Interfaces:** Consumes generated `AdminPaymentOrderOut`/`adminCancelPayment`；produces `payments.cancel(id: number): Promise<PaymentOrder>`，后台 `PaymentOrder` 别名改为 admin DTO，`paymentStatuses` 含 cancelled；仍使用 `paymentKeys.orders` 前缀刷新所有筛选缓存。

- [x] 写 `cancels an unpaid order only after confirmation`：点击取消不发 POST，确认才发一次，成功刷新当前及 cancelled 筛选，原行保留取消时间/admin，显示订阅不变与客户可回套餐重试提示；`prevents duplicate cancellation while pending` 用 deferred 响应验证；`disables cancellation for known paid or terminal orders` 覆盖 paid_at/subscription_id/activated/resolved/cancelled 及取消来源人工记录。
- [x] 写 `keeps the order unchanged when cancellation is rejected` 参数化三个 409 固定码和 503；本地 confirming 但服务称 paid/processing 时显示原因，不伪造 cancelled；`retries cancellation after a closure failure` 验证失败后可再次确认、成功后真实刷新。英文/中文 cancelled、cancelled_payment 和新错误键完整，原 recheck/必填说明 resolve 测试保留。
- [x] 仓库根运行 `pnpm --filter @saiflow/web-admin exec vitest run src/pages/payments.test.tsx`，Expected: 缺按钮、筛选、提示的 RED。
- [x] 在现有页面内增加取消操作组件，使用 danger ConfirmButton 和现有 ErrorText；已知不安全的行禁用，未知 confirming 由服务判定。成功提示只由 HTTP 成功产生，失败不写 optimistic status；提交保护沿用 ConfirmButton/useSubmit，取消不要求处理说明。
- [x] 重跑同一 Vitest 命令及 `pnpm --filter @saiflow/web-admin lint`、`pnpm --filter @saiflow/web-admin exec tsc --noEmit -p tsconfig.json`，Expected: GREEN；原配置链接/核对/处理、租户跳转、时间格式与排序筛选无回归。

### Task 15: PC/LINE 取消终态、退出等待与新订单重试（FR-SYS-184/185/053）

**Files:** Modify `apps/web-pc/src/pages/PaymentReturnPage.tsx`、`apps/web-pc/src/billing/PaymentHistory.tsx`、`apps/web-pc/src/pages/payments.test.tsx`、`apps/web-pc/src/i18n/payments.{en,th,zh}.ts`；`apps/line-mini/src/features/billing/PaymentReturnPage.tsx`、`PaymentHistory.tsx`、`billing.test.tsx`、`apps/line-mini/src/i18n/{en,th,zh}.ts`。回归 `apps/line-mini/src/features/auth/auth.test.tsx`；只有测试证明套餐恢复需改时才局部修改现有 PlansPage。

**Interfaces:** Consumes customer `PaymentOrderOut.status === "cancelled"`；保留 tenant/session query key、GET-only 结果与既有套餐 POST。两端显示已取消、返回套餐；不使用 admin DTO，不重新打开旧 payment_url。

- [x] 写 PC 与 LINE 对称测试 `stops waiting when payment becomes cancelled`：首读 confirming、下一次 GET cancelled，显示取消而非申请收到/仍确认/已开通，推进超过两个 2 秒周期后无继续轮询，已取消不触发订阅激活缓存行为；`opens a cancelled result without polling` 覆盖直达和重新打开；`retains cancelled history without activation dates` 覆盖历史金额/周期、没有伪造新到期日。
- [x] 写 `returns to plans without creating a payment`：返回套餐只有导航/读取，无建单、申请或激活 POST；`creates a new order only after confirming again` 重新手动选择 Kinder/月并确认，新的支付请求对应新引用/URL，不复用旧地址、不出现申请收到。`isolates cancelled results across tenants` 断言其他租户 404、切换缓存不串；保持 PC 匿名 LINE handoff 和 LINE 登录后原 Session 路由的回归。
- [x] 仓库根分别运行 `pnpm --filter @saiflow/web-pc exec vitest run src/pages/payments.test.tsx` 和 `pnpm --filter @saiflow/line-mini exec vitest run src/features/billing/billing.test.tsx src/features/auth/auth.test.tsx`；Expected: cancelled 标签/返回提示等新增断言 RED。已有轮询条件本来只允许 pending/confirming，不为制造 RED 改坏已正确的行为。
- [x] 补充 en/th/zh 取消状态及返回套餐文案；复用两端既有终态分支与链接，未取消的失败/过期/人工/成功、60 秒超时不变。仅当实际回归要求时修正等待渲染，不额外添加客户端写操作或自动取消/自动重试。
- [x] 重跑两个 Vitest 命令及两应用 lint/`exec tsc --noEmit -p tsconfig.json`，Expected: GREEN；新确认前没有业务写请求，未设价申请、有价无链接阻断、组织权限和待审批规则保持。

### Task 16: 文档、全量验证与浏览器验收（FR-SYS-176/178–182/034/184/185/187/053）

**Files:** Modify `docs/30-design/Data-Model.md`、`docs/30-design/adr/ADR-014-stripe-one-time-payments.md`、`docs/10-product/PRD-SaiFlow.md`、`Glossary.md` 以及既有 `User-Manual.md` 中相应章节；更新本 change `verification.md`。不覆盖用户已有 manual/deployment 改动，不手改旧 EPIC/AC 或生成 API-Spec 主体。

**Interfaces:** Consumes Tasks 12–15；produces 每个新增/受影响 AC 的测试证据、明确的真实 Stripe/LINE 未覆盖边界。文档只写当前行为/实体，测试、部署证据仅写 verification.md。

- [x] 局部同步取消权限、记录保留、失败重试、原订阅/配额不变及客户返回套餐路径；ADR 记录关闭会话与 DB 非原子、迟到付款保护和不关闭共享链接。版本记录不塞测试条数或构建 SHA，任何文档/日志不包含真实凭据。
- [x] 使用上述隔离 Python 前缀，先跑全部支付/迁移/计费模块，再不带测试路径跑项目全量 pytest；`uv run ruff check app tests` 在 services/api 内执行。仓库根运行 `openspec validate stripe-one-time-payment --strict`、`git diff --check`、`pnpm test` 和 `pnpm lint`。Expected: 所有必需测试通过、lint/规格/差异检查退出 0；不忽略已有失败或 skipped，不重复并行占用数据库。
- [x] 三应用分别运行 `pnpm --filter @saiflow/<app> exec tsc --noEmit -p tsconfig.json`，其中 app 为 web-pc/web-admin/line-mini；随后分别执行 `pnpm --filter @saiflow/<app> exec vite build --outDir ../../temp/stripe-cancellation-build/<app>`。Expected: TypeScript 和三应用生产打包退出 0，所有打包临时输出在 temp 下；API client/UI 类型由 workspace lint 验证。
- [x] 启动三应用本地 dev server（`pnpm dev:web-admin`、`pnpm dev:web-pc`、`pnpm dev:line-mini`），使用可控的本地模拟 Stripe/API 数据在浏览器验证：后台取消成功/处理中拒绝/部分关闭失败重试/取消筛选；PC 与 LINE confirming → cancelled 停等待、回套餐后手动新建、跨租户不可见；旧配置、核对/处理、离线申请路径无回归。检查 console/network，截图日志只入 temp；浏览器无法使用时明确报告未完成 UI 验证，不能以类型检查代替。
- [x] 对本增量全部工作区差异做安全/锁序/FR-AC 自审；在允许的工具条件下做独立审查，若拒绝或不可用则如实说明作者自审，不换通道绕过限制。记录命令/结果、并发与部分关闭证据、真实 Stripe/真实 LINE 设备边界；不操作 TEST 订单，不代用户支付，也不提交、推送、部署或归档。

## Checkpoints and Execution

Tasks 1–11 的既有实施授权仅适用于已完成的支付与周期分流；本次负责人确认了取消 proposal/delta specs，并要求补充实施计划。取消增量的架构取舍、数据字段、接口和 Tasks 12–16 先交负责人审阅，取得计划实施确认后才开始编码；继续保持主会话逐任务 TDD，不重新选择执行方式。

计划确认不包含操作当前 TEST 订单、提交/推送/TEST 发布或生产发布；这些均需另行明确授权。不得按截图猜订单 ID 或直接改库“重置”，取消只能通过新接口完整核对 Stripe。付款金额变化、权限扩张、自动撤销订阅、退款或新增收费行为不属于本计划。

## Self-review

原任务覆盖保持：FR-SYS-173/174 => Tasks 1/2；175/176 => Task 3；177/178/179 => Task 4；180/181/182 => Tasks 1/3/5；183/184/185 => Task 6；186/187 => Task 7；012/030/034 => Tasks 2/4/8；周期分流及共同回跳 => Tasks 9–11。

取消增量覆盖：
- AC-FR-SYS-176-04、179-05、180-03 => Tasks 12/13；178 取消终态规则 => Task 12。
- AC-FR-SYS-181-03～11 => Task 13 表中各组；181-01/02 原核对/处理 => Tasks 12/13 回归。
- AC-FR-SYS-182-03/04 => Task 13；182-02 凭据不外露 => SDK 脱敏、DTO/审计与 Task 16 检查。
- AC-FR-SYS-034-04 => Tasks 12/13 的幂等/审计/订阅快照断言。
- AC-FR-SYS-187-04～06 => Task 14；187-01～03 的原有筛选/核对/处理保持回归。
- AC-FR-SYS-184-02、185-07/08、053-08/09 => Task 15；185-03/04/06 与 053-06 的登录、租户隔离和回跳保持回归。
- Task 16 汇总每个上述 AC 的实际测试/浏览器证据，不把本计划的测试描述当作已通过证据。

五项取消 Review Focus 都落在上述命名测试中。状态、字段、DTO、operation_id、服务签名与三端调用一致；新 migration 使用 0031，不扩展已发布的 0030；只有平台 admin 可取消，客户结果页只读。部分关闭、晚付款与已处理记录不丢取消来源；所有任务不改当前 TEST 数据，也无未经授权的提交/发布步骤。
