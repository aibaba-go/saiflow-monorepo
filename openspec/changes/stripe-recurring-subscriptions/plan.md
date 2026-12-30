# Stripe Recurring Subscriptions Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `executing-plans` to implement this plan in the main session, task-by-task, with `test-driven-development`. Follow `AI-WORKFLOW.md`; do not use OpenSpec apply. Steps use checkbox syntax for tracking.

**Goal:** 将新的在线购买切换为月付／年付自动续费，接入当前租户的 Stripe 客户门户，取消续费或续费失败不撤销已付款及原有权益。

**Architecture:** 在现有支付模块内分离 Stripe Customer、自动续费关系、账单与本地 `Subscription` 权益。建单先持久化唯一尝试，再用稳定幂等键创建服务端 Checkout；通知与显式核对共用从 Stripe 重读的账单处理逻辑。沿用现有权限、审计、自然月计量和历史一次性付款核对，不建立第二套计费模块。

**Tech Stack:** Python 3.12、FastAPI、SQLAlchemy async、PostgreSQL、Alembic；锁文件及当前虚拟环境中的 Stripe SDK **15.6.2**，其默认 API 为 **2026-08-26.dahlia**；React 18、TypeScript、Ant Design、LINE LIFF、Vitest、pytest、生成的 `@saiflow/api-client`。

**Spec:** [proposal](proposal.md)、[payments](specs/payments/spec.md)、[billing](specs/billing/spec.md)、[web-pc](specs/web-pc/spec.md)、[line-mini](specs/line-mini/spec.md)、[web-admin](specs/web-admin/spec.md)。前置契约见 `stripe-one-time-payment`、`customer-payment-orders`、`admin-edit-subscription-expiry`、`clarify-web-plan-expiry` 的现有变更；本计划不替这些变更同步或归档。

## Global Constraints

- 首次立即扣款起算；旧权益保留、不叠加，不退款、不折算剩余天数。
- 只以核对成功的已付款套餐账单产生该账单实际服务周期的权益；每账单最多一段。未付、待认证、订阅状态及返回页面不发权益。
- 续费失败无额外宽限期；沿用 `starts_at <= now < ends_at`、历史读取及原免费额度规则。年付仍按泰国自然月计量，不重置用量。
- 个人／游客适用 Kinder，组织适用 Starter 及以上；游客不能支付或进门户；组织沿用 owner／`PLAN_APPLY`。有效期内在线只支持同档；待审批线下申请阻止新支付。
- 月／年独立分流；已设价但不可支付不降级为线下申请，未设价沿用原申请工作流。
- 门户只允许周期结束取消；支付方式与账单管理开启，套餐变更关闭。不提供试用、折扣、按比例计费、跨档升级或月年切换。
- 同租户最多一项未终止的在线关系和一个未安全结束的 Checkout 尝试；欠费、处理中、预约取消均阻止重复开通。测试／正式对象不能混用。
- 不把历史一次性购买者自动加入扣款授权。旧订单不再续付，但可读、安全取消及核对迟到付款。
- Customer 不按邮箱或共同用户跨租户复用；客户端不能提交外部 Customer／Subscription／Price／回跳地址。门户 URL 仅即时返回，不缓存、不记录、不持久化。
- STD-005／006 分层；路由不写 SQL、外部调用或事务；生成共享接口，不手写第二份契约。既有迁移不可修改。
- Python 命令在 `services/api/` 执行，JS 命令在仓库根执行。临时脚本、日志、截图和打包输出只入根 `temp/`。
- 保持已确认的 `develop` 工作基线；保留当前所有不相关修改。不得自动提交、推送、部署、归档、配置真实 Stripe 或执行真实付款／退款／取消。

## Review Focus

1. 外部创建成功但客户端／数据库未收到结果：Task 3 的 `test_checkout_unknown_result_recovers_same_attempt` 必须证明不产生第二个可付款 Session；幂等保留窗口外不能盲目重建。
2. 月付／年付账单行多页、非套餐附加行或乱序：Task 4 的 `test_invoice_lines_are_paginated_and_bound`、`test_late_failure_does_not_revoke_paid_invoice` 必须证明只发正确周期一次。
3. 已预约取消但未终止、欠费及历史覆盖更长：Task 7 的 `test_cancelled_renewal_preserves_longer_coverage` 必须证明续扣时间为空、整体权益不被缩短，并保持重复购买阻断。
4. 打开门户期间切换租户、退出会话或撤销权限：Task 6、9、10 的隔离测试必须证明拒绝不调用 Stripe，迟到响应不能跳到旧租户门户。
5. 旧一次性订单看似本地过期但外部付款处理中：Task 5 的 `test_legacy_processing_blocks_recurring_checkout` 必须证明不凭本地期限重新引导付费、不强制关闭处理中支付。

## 数据与事务决策

### 数据实体

扩展 `services/api/app/models/payment.py`，由新迁移 `0035_stripe_recurring_subscriptions.py` 承接当前 `0034`；执行前再次确认 head，若出现其他新迁移则调整编号及 parent，不编辑旧迁移。

| 实体 | 持久字段与约束 | 边界 |
|---|---|---|
| `PaymentLink` | 新增可空 `stripe_price_id`、`interval`、`interval_count`；旧记录保留，新保存必须完整 | 旧链接未重新验证不能用于新建订阅；不联网回填历史 |
| `PaymentOrder` | 新增 `billing_mode`（`one_time`／`subscription`）、`stripe_price_id`、`checkout_state`、`checkout_idempotency_key`、`checkout_started_at`、`checkout_request`、`checkout_expires_at` | 旧行回填 `one_time`；新行显式 `subscription`。`subscription_id` 仍是**本地权益 FK**，绝不改作 Stripe ID |
| `StripeCustomer` | 本地 id、tenant_id、livemode、可空 stripe_customer_id、creation_state、creation_idempotency_key、creation_started_at、创建／更新时间 | `(tenant_id, livemode)` 唯一；外部 `(livemode, stripe_customer_id)` 唯一；外部创建不明仍保留本地记录 |
| `RecurringSubscription` | 本地 id、tenant_id、livemode、customer_id、initial_order_id、可空 stripe_subscription_id、stripe_subscription_item_id、plan_code、period、stripe_price_id、amount、currency、stripe_status、blocking、needs_attention、reason、cancel_at_period_end、cancel_at、current_period_start／end、paid_through、last_synced_at | initial_order_id 唯一；外部 `(livemode, stripe_subscription_id)` 唯一；`blocking=true` 的 tenant_id 部分唯一索引，不允许测试／正式同时绕过租户级阻断 |
| `StripeInvoice` | 本地 id、livemode、stripe_invoice_id、可空 recurring_subscription_id、billing_reason、status、amount_paid、total、currency、period_start／end、paid_at、可空 subscription_id、payment_intent_ids、needs_attention、reason、创建／更新时间 | `(livemode, stripe_invoice_id)` 唯一；非空本地 subscription_id 唯一。未知／错误绑定保留最小证据，不凭通知中的租户声明授予权益 |

新表沿用现有 tenant 外键删除策略、应用角色权限及 tenant-scoped 元数据约定。`checkout_request` 只保存不可变的服务端 Price、Customer、reference、过期时间和白名单回跳参数，不保存凭据、门户地址或银行卡。`blocking` 表示不能新开通，不能直接从 `active` 或本地期限推导；外部状态不明及未解决的重复关系也必须阻断。

### 创建与关闭

1. 验证会话、当前租户与权限，读取并验证链接、价格、门户配置。
2. 统一按 **tenant advisory lock → recurring/customer/order rows → entitlement/audit** 顺序锁定；复查目录、申请、既有关系及所有旧订单支付风险。凡需要多行锁的支付写入路径均遵循该顺序，避免旧取消／通知路径反序。
3. 同一事务保存订单快照、`blocking` 关系、Customer 创建意图及稳定键并提交，再调用 Stripe；不要在网络调用期间持有数据库事务锁。
4. Customer 创建使用持久键；Checkout 使用订单持久键、`mode=subscription`、quantity=1、服务端 Price 和本环境回跳。Session 与 subscription metadata 均携带同一随机订单 reference，不靠邮箱关联。
5. 外部成功后用新事务绑定返回的 Customer／Session。失败分为明确未创建与结果不明；不明保留阻断及证据，重试只恢复同一尝试。
6. Session 请求的 `expires_at` 和其他参数一经提交不得变化。幂等重放只在 Stripe 明确保留键的窗口内进行；超过首次请求 24 小时仍不明时仅查询恢复或转人工，不再发创建请求。不能把本地过期或一次空列表当作外部不存在的证明。
7. 未付订单只有核对所有关联 Session、初始 invoice 和 Subscription 无已付／处理中／未知风险，并关闭开放 Session 及仍可扣款的未付关系后才安全结束。已付关系的续费取消只能走门户，不能复用取消未付订单按钮。

### 账单与状态

- Gateway 显式使用锁定 API 版本重读；通知只取事件类型／对象 ID／最小关联线索，不依赖旧 API 版本完整对象结构。
- SDK 15.6.2 的 invoice 关系来自 `parent.subscription_details.subscription`；行的关系来自 `parent.subscription_item_details`，价格来自 `pricing.price_details.price`，服务周期来自行 `period`。订阅当前周期来自匹配的 `items.data[].current_period_start/end`，不是假定顶层字段。
- 全量读取 invoice lines 和 payments 的分页。只接受绑定正确的 `subscription_create`／`subscription_cycle`、一个 quantity=1 的授权套餐服务行、非 proration、金额／币种／livemode 一致；异常附加项目或错误周期保留人工原因，不随意取第一行。
- 付款判断用重新读取的 invoice `status == paid` 及实际付款证据，不依赖当前 SDK 中不存在的顶层 `paid`／`paid_out_of_band`。非零账单核对 invoice payments 的成功 PaymentIntent；不把外部手工标记已付当作自动扣款成功。合法零价账单不虚构 PaymentIntent。
- 固定使用账单服务行的 S、E，以 UTC aware datetime 传给现有 `set_subscription(..., starts_at=S, ends_at=E, source="online_payment")`；不走其默认同档顺延。旧一次性到账继续走原默认规则。
- 账单绑定与本地权益、首次订单激活、audit 在一个事务内；invoice 唯一键＋行锁＋tenant lock 防重复。迟到失败不能清除已付关联或倒退权益；处理失败保留已提交事件收件记录并可重试。
- Subscription 更新／终止只同步关系及取消安排，不发／删权益。只有确认关系终止且旧 Session／支付风险安全结束才解除阻断。未知外部第二项付费关系另存证据、转人工，不能给同租户重复权益或宣称已停止所有续扣。

### 门户与查询

- 使用 Stripe 账户**默认且 active 的门户配置**，不新增客户端或 UI 可选配置 ID。读取并检查 invoice history、payment method update、subscription cancel `at_period_end`／proration `none` 开启，subscription update 关闭；配置与对象的 livemode 必须匹配。没有符合条件的默认配置则明确未就绪，不自动修改 Stripe 设置。
- 普通 GET 只读取本地记录；就绪报告可以只读读取门户配置，但不得核对／发放权益、建 Customer 或创建 Session。外部就绪检查失败仍能返回历史数据和不可用原因。
- 新购买及每次门户创建再次实时验证门户配置；不能仅信任旧就绪报告。
- 固定 Checkout 返回现有 `/billing/return?session_id={CHECKOUT_SESSION_ID}`，取消与门户返回本环境 `/plans`，门户返回带固定 `portal_return=1`。仅使用配置的 `web_pc_origin` 及服务器固定路径，不接受客户端返回地址。
- 返回标记只触发授权 POST 显式同步；返回页面、轮询 GET 不证明付款或取消。取消／终止的 `next_charge_at` 必须为空；欠费不能将当前 Stripe 周期显示为已付。
- 整体可用到期仍由现有 `final_coverage` 计算。只有关联 `StripeInvoice.subscription_id` 的权益不可通过本地 expiry 编辑；历史一次性、admin／application／auto 权益保持原编辑规则。

## 接口契约

模型都定义在现有 `app/schemas/payment.py`；下列 datetime 为可空 aware datetime 输出，金额为 Stripe 最小货币单位整数。

- `PaymentOption` 新增 `stripe_price_id: str`、`interval: Literal["month", "year"]`、`interval_count: Literal[1]`；`PaymentLinkOut` 同步。旧未经验证链接只出现在后台记录，不成为可购买 option。
- `PaymentConfigOut` 保留凭据存在性，增加 `portal_ready: bool`、`portal_reason: str | None`、`portal_livemode: bool | None`；不输出密钥或门户 URL。删去 UI 对共享链接 `return_url_ok` 的依赖。
- `PaymentOrderOut` 增加 `billing_mode`、`recurring_subscription_id: int | None`、`invoice_id: int | None`；原本地权益周期和客户安全字段保留。
- `RecurringSubscriptionOut`：id、plan_code、period、amount、currency、livemode、stripe_status、needs_attention、reason、cancel_at_period_end、cancel_at、paid_through、next_charge_at、blocking、last_synced_at。外部 Customer／Subscription ID 仅在 admin 扩展输出，不接受客户输入。
- `StripeInvoiceOut`：id、recurring_subscription_id、billing_reason、status、amount_paid、total、currency、livemode、period_start、period_end、paid_at、subscription_id、needs_attention、reason；admin 扩展含外部 invoice ID，不输出原始载荷或付款方式。
- `RecurringBillingOut`：`subscription: RecurringSubscriptionOut | None`、`final_ends_at: datetime | None`、`portal_ready: bool`、`portal_reason: str | None`。
- `PortalSessionOut`：`url: str`，只供即时跳转；响应 `Cache-Control: no-store`，请求无 body。
- `SubscriptionExpiryOut` 增加 `editable: bool`、`edit_reason: str | None`；保护的修改返回 HTTP 409 `stripe_period_managed`，不改变任何行。

保留现有订单路由／operation IDs；新增路由在静态路径优先的位置注册，复用现有客户／admin Router、CSRF 与权限依赖：

| 方法／路径 | operation_id | 返回 | 副作用 |
|---|---|---|---|
| GET `/api/v1/billing/payments/subscription` | `getRecurringBilling` | RecurringBillingOut | 只读 |
| GET `/api/v1/billing/payments/invoices` | `listPaymentInvoices` | list[StripeInvoiceOut] | 当前租户只读 |
| POST `/api/v1/billing/payments/subscription/sync` | `syncRecurringBilling` | RecurringBillingOut | 核对当前租户已绑定关系／尝试与账单，不创建新授权 |
| POST `/api/v1/billing/payments/portal` | `createPaymentPortal` | PortalSessionOut | 创建当前租户短期门户 |
| GET `/api/v1/admin/payment-subscriptions` | `adminPaymentSubscriptions` | list[AdminRecurringSubscriptionOut] | 只读，可选 tenant_id |
| GET `/api/v1/admin/payment-invoices` | `adminPaymentInvoices` | list[AdminStripeInvoiceOut] | 只读，可选 tenant_id |
| POST `/api/v1/admin/payment-subscriptions/{subscription_id}/recheck` | `adminRecheckSubscription` | AdminRecurringSubscriptionOut | 指定关系／未处理关联事件核对 |

不创建客户可直接设置 `cancel_at_period_end` 的接口，不提供新退款 API。旧订单 recheck、admin resolve 与筛选保持；对新订阅首付 recheck 转入共同账单核对。

## 执行与测试命令

- 单元测试：在 `services/api/` 使用 `./.venv/Scripts/python.exe -m pytest <path> -q`。非 Windows 用同一项目虚拟环境的 `bin/python`，不调用系统 Python。
- 集成测试：同一命令加 `REQUIRE_INTEGRATION=1`，必须先有完整、已验证的 `TEST_DB_*`。`TEST_DB_HOST` 仅 loopback，`TEST_DB_NAME` 必须匹配 `saiflow_test_[a-z0-9_]+`。现有 fixture 会迁移、重置角色并 TRUNCATE，**只能运行在专用可丢弃本地集群**，不得借用 dev／还原业务库／远端数据库，不并行运行共享该库的 pytest 进程。
- 当前未确认可用的受保护测试数据库，不能预填历史端口／口令或将 skip 当作通过。若缺环境，先报告该验证阻塞；不绕过 `tests/db_target_guard.py`，不执行生产迁移。
- 前端使用 `pnpm --filter @saiflow/<app> exec vitest run <files>`；失败必须是新增行为断言失败，不能以环境／导入错误冒充 RED。
- 每项步骤完成后更新此计划勾选。实际命令结果、测试条数和浏览器证据写 `verification.md`，不填入产品文档。没有用户提交授权，不运行任何 git add／commit 步骤。

---

### Task 1: 持久模型与迁移约束

**Files:**
- Modify: `services/api/app/models/payment.py`、`services/api/app/models/__init__.py`。
- Create: `services/api/alembic/versions/0035_stripe_recurring_subscriptions.py`。
- Test: `services/api/tests/integration/test_recurring_payment_schema.py`。

**Interfaces:**
- Consumes: `app.db.Base`／`SCHEMA`、现有 Tenant／PaymentOrder／Subscription、迁移 0034 和现有 app role grants。
- Produces: 上表的 `StripeCustomer`、`RecurringSubscription`、`StripeInvoice` ORM 类及扩展列；不改变 `Subscription` 的本地身份。

**FR:** FR-SYS-176、177、201、203～205、207。

- [ ] 写 `test_recurring_payment_constraints`：同租户两个 blocking 行失败；不同租户允许；相同 live invoice 重复失败；同外部 ID 不同 live 不混用；同 invoice 权益不能重复关联。写 `test_migration_preserves_one_time_orders`，验证原订单、取消来源、权益和审计值不变，旧行 mode 为 one_time。
- [ ] 运行 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_recurring_payment_schema.py -q`，确认针对缺失模型／约束的 RED；仅在受保护数据库运行。
- [ ] 实现模型；在同一受保护目标上用 `alembic revision --autogenerate` 生成迁移后检查类型、索引、回填、外键、app 角色权限。迁移不联网、不建立外部 Customer，不删除旧列／订单。
- [ ] 重跑同命令及现有 `tests/integration/test_billing_schema.py`，预期 GREEN；检查 migration head 单一、应用角色能使用新表。

### Task 2: Gateway、周期价格与门户就绪

**Files:**
- Modify: `services/api/app/integrations/stripe.py`、`services/api/app/dependencies.py`、`services/api/app/services/payment_link_service.py`。
- Modify: `services/api/tests/integration/fake_stripe.py`、`services/api/tests/unit/test_stripe_gateway.py`、`services/api/tests/integration/test_payment_links.py`。

**Interfaces:**
- Consumes: 新 PaymentLink 列、`Plan`、`Settings`、现有 `StripeGateway.find_link(url: str) -> dict`。
- Produces: `StripeGateway.create_customer(tenant_id: int, *, idempotency_key: str) -> dict`、`create_checkout(*, customer_id: str, price_id: str, reference: str, expires_at: int, success_url: str, cancel_url: str, idempotency_key: str) -> dict`、`find_checkout_sessions(customer_id: str, reference: str) -> list[dict]`；`retrieve_subscription(subscription_id: str) -> dict`、`retrieve_invoice(invoice_id: str) -> dict`、`list_invoices(subscription_id: str) -> list[dict]`、`retrieve_payment_intent(intent_id: str) -> dict`、`cancel_unpaid_subscription(subscription_id: str) -> dict`、`retrieve_portal_configuration() -> dict`、`create_portal(*, customer_id: str, configuration_id: str, return_url: str) -> dict`，均 async。
- Produces: `portal_readiness(gateway: StripeGateway | None) -> dict`（async，ready/reason/livemode）；`validate_link(found: dict, plan: Plan, period: str) -> dict` 返回已验证 Price 元数据；`list_config(db: AsyncSession, settings: Settings, gateway: StripeGateway | None) -> dict`；`availability(db: AsyncSession, ctx: TenantContext, settings: Settings, gateway: StripeGateway | None) -> list[dict]`，均 async。
- Produces: `get_optional_stripe_gateway(request: Request) -> StripeGateway | None`，仅在凭据缺失时 None；现有严格 gateway 依赖仍报 503。

**FR:** FR-SYS-173、174、175、182、202、030。

- [ ] 写 `test_recurring_link_interval_validation`：one_time、interval_count=2、年价放月入口、quantity>1／adjustable、多个项目拒绝；month/year count=1 通过。正式 THB 599 对应 59900，59800 拒绝；测试 USD 2000 可与目录不同，但周期不能不同。
- [ ] 写 `test_checkout_gateway_sets_subscription_mode_and_stable_key`、`test_portal_configuration_requires_period_end_cancellation`，精确断言 qty1、metadata/reference、固定回跳、请求幂等键、配置取消 at_period_end／none、无套餐变更；不允许 Gateway 自动更改配置。
- [ ] 运行单元测试命令及受保护 `tests/integration/test_payment_links.py`，确认 RED。
- [ ] 用 SDK 15.6.2 的 `client.v1` async 服务实现以上方法，显式锁定 API 版本；全量分页，不添加手工 HTTP 请求或任意链接 fetch。修改链接校验、无凭据／外部失败就绪报告；Fake 保留原links／sessions，新增customers／subscriptions／invoices／portal_sessions字典和requests调用记录，支持portal配置及可注入超时／结果丢失，不调用网络。
- [ ] 重跑上述测试，预期 GREEN；原精确 buy.stripe.com URL、安全验签、凭据遮蔽及外部错误映射保持。

### Task 3: 服务端建单、并发与不明结果恢复

**Files:**
- Modify: `services/api/app/repositories/payment_repo.py`、`services/api/app/services/payment_order_service.py`。
- Create: `services/api/app/services/recurring_payment_service.py`、`services/api/tests/integration/test_recurring_checkout.py`。
- Modify: `services/api/tests/integration/test_payment_orders.py`。

**Interfaces:**
- Consumes: Task 1 模型、Task 2 gateway、`may_pay(ctx)`、`subscription_service.TENANT_LOCK`。
- Produces: repo async `customer(db, tenant_id: int, livemode: bool, *, lock: bool = False) -> StripeCustomer | None`、`current_recurring(db, tenant_id: int, *, lock: bool = False) -> RecurringSubscription | None`、`recurring(db, subscription_id: int, *, lock: bool = False) -> RecurringSubscription | None`、`recurring_by_stripe(db, stripe_id: str, livemode: bool, *, lock: bool = False) -> RecurringSubscription | None`、`invoice_by_stripe(db, invoice_id: str, livemode: bool, *, lock: bool = False) -> StripeInvoice | None`；db 均 AsyncSession。
- Produces: `payment_order_service.create(db: AsyncSession, ctx: TenantContext, gateway: StripeGateway, code: str | None, period: str | None) -> tuple[PaymentOrder, str]`（async，保留签名）；`recurring_payment_service.recover_checkout(db: AsyncSession, gateway: StripeGateway, order_id: int) -> tuple[PaymentOrder, str | None]`（async），恢复只使用原请求／键，不新建订单。

**FR:** FR-SYS-175、176、194、203～205。

- [ ] 写 `test_checkout_unknown_result_recovers_same_attempt`：Fake 已建 cs_1 后抛连接错误；重试取得 cs_1，Customer／Session 各一次，原 reference、expires_at、参数不变。写超过 24h 不明测试，断言无第二次创建，仅查询／人工阻断。
- [ ] 写 `test_two_clients_create_one_payable_checkout`（独立 DB sessions＋受控 barrier）：月／年并发最多一个 blocking 关系和一个可付 Session，其他请求 409。写已欠费／预约取消、离线申请、资格／配置改动和历史不安全订单阻断断言。
关键断言写入 `test_checkout_unknown_result_recovers_same_attempt`，其中 reserved_order／reserved_reference 在首次超时后从DB读取，恢复结果为 restored_order／payment_url：

```python
assert restored_order.id == reserved_order.id
assert restored_order.reference == reserved_reference
assert payment_url == fake.sessions["cs_1"]["url"]
assert len(fake.customers) == len(fake.sessions) == 1
```

- [ ] 运行 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_recurring_checkout.py -q`，确认 RED。
- [ ] 按创建事务决策实现 reservation、持久键、Customer／Checkout 创建及恢复；repo 只 CRUD、不 commit。新成功返回 Session URL，不再拼共享 Payment Link URL。只在有外部安全证据时解除 blocking。
- [ ] 重跑新测试及改为 recurring fixture 的 `test_payment_orders.py`，预期 GREEN；GET 和迁移不会创建外部授权。旧付款 fixture 保留明确 one_time 工厂供 Task 5 使用。

### Task 4: 已付款账单权益与通知收敛

**Files:**
- Modify: `services/api/app/services/recurring_payment_service.py`、`services/api/app/services/payment_webhook_service.py`、`services/api/app/repositories/payment_repo.py`。
- Create: `services/api/tests/unit/test_recurring_invoice_period.py`、`services/api/tests/integration/test_recurring_invoices.py`。
- Modify: `services/api/tests/integration/test_payment_webhooks.py`。

**Interfaces:**
- Consumes: Task 1～3；现有 `subscription_service.set_subscription(db, *, tenant_id, plan_code, period, starts_at, ends_at, source, admin_id, application_id=None)`。
- Produces: frozen `InvoicePeriod(starts_at: datetime, ends_at: datetime, stripe_price_id: str, stripe_subscription_item_id: str)`；纯函数 `invoice_period(invoice: dict, subscription: RecurringSubscription) -> InvoicePeriod`，异常为可追溯 AppError。
- Produces: async `reconcile_invoice(db: AsyncSession, gateway: StripeGateway, invoice_id: str) -> StripeInvoice`、`sync_subscription(db: AsyncSession, gateway: StripeGateway, stripe_subscription_id: str) -> RecurringSubscription | None`。前者使用唯一 invoice 与 tenant 锁，后者不自行发权益；事件 receive 保留现有先收件提交再处理边界。

**FR:** FR-SYS-177、178、201、204、206、207、012。

- [ ] 写 `test_invoice_lines_are_paginated_and_bound`：匹配 Price／item 在第二页时正确获取；不取无关第一行；多套餐行、错误 Customer／live／金额、proration／非 subscription 原因拒绝并保留人工记录。月／年 S、E 直接等于账单行，不等于旧 end 或处理 now。
- [ ] 写 `test_paid_invoice_is_idempotent_across_events_and_recheck`：同 invoice 不同 event、两次核对、并发只一条本地权益。写 `test_late_failure_does_not_revoke_paid_invoice`、支付成功晚于 S 仍只发 S→E、收件提交后处理回滚可重试。
- [ ] 写未付 invoice、仅 Checkout completed、仅 subscription active／updated 均零新增权益；写 `test_external_duplicate_subscription_requires_attention`，保留外部第二关系且零重复权益／自动退款调用。
关键单元测试 `test_invoice_service_period_is_exact` 的fixture使用 price_month／si_month、账单行周期2026-12-01至2027-01-01，旧权益结束更晚；从datetime导入UTC／datetime：

```python
period = invoice_period(invoice, relation)
assert period.starts_at == datetime(2026, 12, 1, tzinfo=UTC)
assert period.ends_at == datetime(2027, 1, 1, tzinfo=UTC)
assert period.stripe_price_id == "price_month"
assert period.stripe_subscription_item_id == "si_month"
```

重复通知＋核对后读取该invoice和关联权益，`test_paid_invoice_is_idempotent_across_events_and_recheck` 必须断言：

```python
assert len(entitlements) == 1
assert invoice_row.subscription_id == entitlements[0].id
assert entitlements[0].starts_at == period.starts_at
assert entitlements[0].ends_at == period.ends_at
```

- [ ] 运行 `./.venv/Scripts/python.exe -m pytest tests/unit/test_recurring_invoice_period.py -q` 及 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_recurring_invoices.py -q`，确认 RED。
- [ ] 实现 SDK 对象解析、绑定／真实付款核对、invoice upsert／行锁与精确权益调用；扩展通知支持 invoice.paid、invoice.payment_succeeded、invoice.payment_failed、invoice.payment_action_required、customer.subscription.updated／deleted。Checkout 只触发重读关联 invoice；退款／争议关联到 invoice 付款证据后仍转人工，不自动撤销权益。
- [ ] 重跑上述测试及既有 webhook 测试，预期 GREEN；签名无效不持久化，失败事件不误标成功，迟到终止不撤销已付款周期。

### Task 5: 新旧订单续付、安全取消与锁顺序

**Files:**
- Modify: `services/api/app/services/customer_payment_service.py`、`services/api/app/services/payment_webhook_service.py`、`services/api/app/services/payment_order_service.py`。
- Modify: `services/api/tests/integration/test_customer_payment_orders.py`、`services/api/tests/integration/test_payment_cancellation.py`。
- Create: `services/api/tests/integration/test_recurring_cancellation.py`。

**Interfaces:**
- Consumes: Task 3 recover_checkout、Task 4 reconcile_invoice、现有 customer order 授权、actor/audit。
- Produces: 现有 async `resume(db, ctx, gateway, order_id) -> tuple[PaymentOrder, str | None]`、`cancel(db, ctx, gateway, order_id) -> PaymentOrder` 和 admin cancel／recheck 对 one_time/subscription 的安全分流；不新增客户端可选 mode。

**FR:** FR-SYS-194、195、205；保留 FR-SYS-187。

- [ ] 写 `test_legacy_resume_is_denied_but_late_payment_keeps_old_rules`：旧待支付不能继续；迟到旧已付按旧快照和默认同档顺延，不创建 Customer／Subscription。
- [ ] 写 `test_legacy_processing_blocks_recurring_checkout`；写 subscription 初始 invoice 已付／处理中拒绝未付取消，open unpaid Session 关闭且安全终止未付关系才成功；关闭一半失败保留已关闭 IDs、首次来源，重试不重复已完成动作。
- [ ] 写 customer/admin cancel、invoice paid 和 resume 交错测试，断言无死锁、无“已取消且自动发新权益”、无第二可付 Session。外部无配置 503，不本地伪成功。
在旧one_time无Customer的fixture中，`test_legacy_resume_is_denied_but_late_payment_keeps_old_rules` 的续付部分断言：

```python
assert response.status_code == 409
assert len(fake.customers) == len(fake.subscriptions) == 0
assert old_entitlements_after_resume == old_entitlements_before_resume
```

- [ ] 运行 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_recurring_cancellation.py tests/integration/test_payment_cancellation.py tests/integration/test_customer_payment_orders.py -q`，确认新增行为 RED。
- [ ] 实现按 mode 分流及安全关闭；恢复只能返回原仍可付 Session URL，旧 one_time 不拼支付 URL。将涉及新旧共享写入路径的锁顺序统一；保留历史状态／首个取消身份／退款和人工处理能力。
- [ ] 重跑三套测试及 `test_recurring_checkout.py`，预期 GREEN；已付关系只能门户取消续费，不能被未付取消接口终止。

### Task 6: 门户、显式同步与租户权限

**Files:**
- Create: `services/api/app/services/payment_portal_service.py`、`services/api/tests/integration/test_payment_portal.py`。
- Modify: `services/api/app/services/recurring_payment_service.py`、`services/api/app/routers/payments.py`、`services/api/app/routers/admin_payments.py`、`services/api/app/schemas/payment.py`。

**Interfaces:**
- Consumes: Task 2 portal readiness／create_portal、Task 3 customer绑定、Task 4同步；现有 TenantContext、AdminContext、CSRF。
- Produces: async `payment_portal_service.create(db: AsyncSession, ctx: TenantContext, gateway: StripeGateway, settings: Settings) -> str`；async `recurring_payment_service.sync_for_tenant(db: AsyncSession, ctx: TenantContext, gateway: StripeGateway) -> None`，只恢复已绑定尝试及账单；admin 指定关系 recheck 同用该处理器，不创建新授权。
- Produces: 接口表中的 createPaymentPortal、syncRecurringBilling、adminRecheckSubscription，以及相应输出 schemas。

**FR:** FR-SYS-182、202、203、206。

- [ ] 写 `test_portal_binds_current_tenant_and_mode`：同用户同邮箱的个人／O／P 分别不同 Customer；为 O 请求只用 O 的 Customer。无权限403、其他租户404、游客401、缺CSRF403，拒绝时 Fake 调用数为0。
- [ ] 写伪造 customer／subscription／price／return_url 请求拒绝测试；欠费仍可门户；默认配置缺失、即时取消／套餐更新开启、配置 live 不符时拒绝创建；不自动修配置。
- [ ] 写 `test_portal_url_is_not_stored_logged_or_cached` 与 `test_portal_return_is_not_cancellation_confirmation`；同步失败报告错误，原权益／状态保留；重复 sync 一次权益、零新授权。
`test_portal_url_is_not_stored_logged_or_cached` 捕获成功response／日志及DB记录；缺CSRF另用全新Fake fixture断言：

```python
assert response.status_code == 200
assert response.headers["cache-control"] == "no-store"
assert response.json()["url"] not in captured_application_logs
assert response.json()["url"] not in persisted_application_values
assert rejected_response.status_code == 403
assert len(rejected_fake.portal_sessions) == 0
```

- [ ] 运行 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_payment_portal.py -q`，确认 RED。
- [ ] 实现路由薄层、无 body 门户请求额外参数拒绝、服务器回跳、审计和 no-store；URL 不入 audit／日志／ORM。新增静态路径在动态订单路径前，避免被 order_id 匹配。
- [ ] 重跑该测试及 `test_recurring_invoices.py`，预期 GREEN；GET 与未确认返回均不修改付款／取消状态。

### Task 7: 查询、价格快照与到期编辑边界

**Files:**
- Modify: `services/api/app/repositories/payment_repo.py`、`services/api/app/services/recurring_payment_service.py`、`services/api/app/services/subscription_service.py`、`services/api/app/services/payment_order_service.py`。
- Modify: `services/api/app/schemas/payment.py`、`services/api/app/schemas/billing.py`、`services/api/app/routers/payments.py`、`services/api/app/routers/admin_payments.py`、`services/api/app/routers/billing.py`。
- Modify: `services/api/tests/integration/test_subscription_expiry.py`、`services/api/tests/integration/test_billing_subscriptions.py`。
- Create: `services/api/tests/integration/test_recurring_billing_queries.py`。

**Interfaces:**
- Consumes: Task 1实体、现有 final_coverage／current／set_final_expiry、Task 6输出schemas。
- Produces: async repo `recurring_records(db: AsyncSession, tenant_id: int | None = None) -> list[RecurringSubscription]`、`invoices(db: AsyncSession, tenant_id: int | None = None) -> list[StripeInvoice]`；客户必须传已授权 tenant_id。
- Produces: async `billing_snapshot(db: AsyncSession, ctx: TenantContext, gateway: StripeGateway | None) -> dict`、`serialize_subscription(db: AsyncSession, subscription: RecurringSubscription, *, admin: bool = False) -> dict`；接入接口表的四项 GET。快照中正常 next_charge_at 仅在无预约取消／终止且当前周期有效时取匹配 item 末尾，欠费的历史日期不冒充下一次正常扣款。
- Produces: StripeInvoice 关联权益的 expiry editable=false／reason；set_final_expiry 的 409保护，不改变非 Stripe 编辑默认值或 set_subscription 的顺延规则。

**FR:** FR-SYS-180、207、012、030；保留 FR-SYS-184、185、187。

- [ ] 写 `test_cancelled_renewal_preserves_longer_coverage`：已付 E、旧权益 L>E、预约取消，paid_through=E、final_ends_at=L、next_charge_at=null；E 后仍按旧权益可识别，关系终止同步前新购买仍阻断。
- [ ] 写 `test_catalog_change_does_not_mutate_authorized_price`：授权 59800 THB，目录改650、清除链接后关系仍59800。写 GET 重复查询零 Stripe 创建／invoice核对／权益写入；凭据缺失仍可看历史。
- [ ] 写 Stripe关联权益 expiry修改409且账单／权益不变；历史 one_time及admin权益仍按原规则编辑。写欠费到E无其他权益／免费额度时识别402，组织可用免费额度例外与月度用量不变。
`test_cancelled_renewal_preserves_longer_coverage` 固定now=2026-12-15 UTC、E=2027-01-01 UTC、L=2027-07-01 UTC，并直接断言billing_snapshot的datetime输出：

```python
assert snapshot["subscription"]["paid_through"] == E
assert snapshot["subscription"]["cancel_at_period_end"] is True
assert snapshot["subscription"]["next_charge_at"] is None
assert snapshot["subscription"]["blocking"] is True
assert snapshot["final_ends_at"] == L
```

- [ ] 运行 `REQUIRE_INTEGRATION=1 ./.venv/Scripts/python.exe -m pytest tests/integration/test_recurring_billing_queries.py tests/integration/test_subscription_expiry.py tests/integration/test_billing_subscriptions.py -q`，确认 RED。
- [ ] 实现本地列表、状态／价格／paid_through／整体覆盖分离和权限／隐私输出；后台显示外部 ID、人工原因，不输出原始 payload。仅通过 invoice FK 判断 Stripe 管理权益，不能把所有 online_payment 来源一概锁死。
- [ ] 重跑同命令及 `test_billing_prices.py`、`test_billing_metering.py`，预期 GREEN；不改免费额度、自然月配额或历史到期规则。

### Task 8: 生成 API 与后台配置／核对 UI

**Files:**
- Generate: `docs/30-design/openapi.json`、`docs/30-design/openapi-integration.json`、`packages/api-client/src/generated/schema.ts`，通过根命令 `pnpm generate:api-client`；`docs/30-design/API-Spec.md` 只在Task 11更新接口导航，不重写契约。
- Modify: `apps/web-admin/src/services/payments.ts`、`apps/web-admin/src/components/PaymentLinkDialog.tsx`、`apps/web-admin/src/pages/PlansPage.tsx`、`apps/web-admin/src/pages/PaymentOrdersPage.tsx`、`apps/web-admin/src/pages/TenantBillingPage.tsx`。
- Modify: `apps/web-admin/src/i18n/payments.en.ts`、`apps/web-admin/src/i18n/payments.zh.ts`、`apps/web-admin/src/pages/payments.test.tsx`。
- Create: `apps/web-admin/src/pages/recurring-payments.test.tsx`。

**Interfaces:**
- Consumes: Task 6～7 operation IDs及生成的 components／paths。
- Produces: admin `payments.subscriptions(tenantId?: number)`、`invoices(tenantId?: number)`、`recheckSubscription(id: number)` Promise wrappers，使用 api.GET／POST 和生成path，不手写 HTTP／DTO；保留旧订单管理。

**FR:** FR-SYS-186、210、207。

- [ ] 先运行根 `pnpm generate:api-client`；生成输出与后端一致，不新增接入专用API的客户支付／后台端点。运行 `pnpm --filter @saiflow/api-client lint` 及其 tests，要求 GREEN。
- [ ] 写配置test：显示 recurring Price／月年／实际金额／live；删除共享链接returnWarning；无凭据只禁链接编辑，不禁目录价格；配置失败保留旧值；门户未就绪原因可见。
- [ ] 写关系／初付／续费账单、核对失败后重试、预约取消和L>E显示、Stripe周期expiry不可编辑／非Stripe可编辑、已付关系不提供未付取消的测试；中文／英文完整。
- [ ] 运行 `pnpm --filter @saiflow/web-admin exec vitest run src/pages/payments.test.tsx src/pages/recurring-payments.test.tsx`，确认新增UI断言 RED。
- [ ] 实现现有页面中的关系／账单展示和显式核对，沿用Query失效刷新及主题tokens；不新增权限／导航体系，不在UI修改Stripe门户配置或已授权Price。
- [ ] 重跑同测试及 web-admin lint／tsc，预期 GREEN；保留旧核对、人工resolve、筛选、租户跳转与取消来源。

### Task 9: PC 自动续费确认、状态与我的订单

**Files:**
- Modify: `apps/web-pc/src/billing/payments.ts`、`apps/web-pc/src/billing/PayDialog.tsx`、`apps/web-pc/src/billing/PaymentHistory.tsx`、`apps/web-pc/src/billing/PaymentActions.tsx`。
- Create: `apps/web-pc/src/billing/RecurringSubscriptionCard.tsx`。
- Modify: `apps/web-pc/src/pages/PlansPage.tsx`、`apps/web-pc/src/pages/OrdersPage.tsx`、`apps/web-pc/src/pages/PaymentReturnPage.tsx`；`apps/web-pc/src/i18n/payments.en.ts`、`apps/web-pc/src/i18n/payments.zh.ts`、`apps/web-pc/src/i18n/payments.th.ts`。
- Modify: `apps/web-pc/src/pages/payments.test.tsx`。
- Create: `apps/web-pc/src/pages/recurring-payments.test.tsx`。

**Interfaces:**
- Consumes: 生成 `RecurringBillingOut`／`StripeInvoiceOut`／`PortalSessionOut` 及 Task 6～7 routes。
- Produces: PC `payments.subscription()`、`invoices()`、`syncSubscription()`、`portal()` Promise wrappers；`RecurringSubscriptionCard({ billing: RecurringBillingOut, onManage: () => void, onSync: () => void, busy: boolean })`，输出按现有props interface约定。

**FR:** FR-SYS-183、208、180、202、207。

- [ ] 写月／年确认自动续费、首次立即起算／旧权益不叠加文案、授权金额／币种展示；未设价申请和已设价不可用不能fallback的测试。
- [ ] 写预约取消 paid E／整体L／无next-charge、欠费不显示已付、已有关系不能二次开通、My Orders区分历史one_time／订阅初付／续费的测试；初始invoice不再与同初始order重复展示。
- [ ] 写 `test_late_portal_response_does_not_navigate_after_tenant_change`、登出／撤权同类、门户返回触发POST同步失败不报取消成功；历史结果GET保持只读，订单／关系查询key包含tenant和user，错误数据不跨租户显示。
- [ ] 运行 `pnpm --filter @saiflow/web-pc exec vitest run src/pages/payments.test.tsx src/pages/recurring-payments.test.tsx`，确认 RED。
- [ ] 实现Card、确认文案、服务调用和三语资源；复用已有 mounted／user／tenant响应守卫，portal返回标记消费后清除，失败允许显式重试，不以GET轮询修改付款。
- [ ] 重跑同测试及 web-pc lint／tsc，预期 GREEN；原待审批提示、独立我的订单、未付取消与结果页无回归。

### Task 10: LINE Mini 同等行为与外部浏览器

**Files:**
- Modify: `apps/line-mini/src/features/billing/payments.ts`、`apps/line-mini/src/features/billing/PlansPage.tsx`、`apps/line-mini/src/features/billing/OrdersPage.tsx`、`apps/line-mini/src/features/billing/PaymentReturnPage.tsx`、`apps/line-mini/src/features/billing/PaymentActions.tsx`。
- Create: `apps/line-mini/src/features/billing/RecurringSubscriptionCard.tsx`。
- Modify: `apps/line-mini/src/i18n/en.ts`、`apps/line-mini/src/i18n/zh.ts`、`apps/line-mini/src/i18n/th.ts`；`apps/line-mini/src/features/billing/billing.test.tsx`、`apps/line-mini/src/features/billing/orders.test.tsx`。
- Create: `apps/line-mini/src/features/billing/recurring-payments.test.tsx`。

**Interfaces:**
- Consumes: 与Task 9相同生成接口、现有 LIFF／session／tenant hooks。
- Produces: Mini payments同名 subscription／invoices／syncSubscription／portal wrappers；Mini Card同一props签名，但使用现有移动端组件／主题，不引入Ant Design或跨应用组件导入。

**FR:** FR-SYS-053、209、180、202、207。

- [ ] 写与PC同等的初始确认、paid E／整体L、失败续费、状态、权限、My Orders和三语断言；保留pending申请目标与提交时间位于顶部、无新增导航入口。
- [ ] 写 LIFF中 Checkout／portal 使用 `liff.openWindow({url, external:true})`，普通浏览器正常导航；portal返回不强制PC登录、不误报取消；未获授权不打开窗口。
- [ ] 写迟到 portal／checkout／sync 响应在租户切换、session失效、PLAN_APPLY撤销时不导航／不刷新旧租户数据；沿用AbortController和当前身份守卫。
- [ ] 运行 `pnpm --filter @saiflow/line-mini exec vitest run src/features/billing/billing.test.tsx src/features/billing/orders.test.tsx src/features/billing/recurring-payments.test.tsx`，确认 RED。
- [ ] 实现Card、状态／账单及三语文案；不复制PC组件、不改计量，保留现有LINE返回会话和登录流程。
- [ ] 重跑同测试及Mini auth测试、lint／tsc，预期 GREEN；检查320px／390px内容无横向溢出。

### Task 11: 产品、架构与运行前置说明

**Files:**
- Modify: `docs/10-product/PRD-SaiFlow.md`、`docs/10-product/Vision-Scope.md`、`docs/10-product/Glossary.md`、`docs/10-product/User-Manual.md`；`docs/30-design/Data-Model.md`、`docs/30-design/Architecture.md`、`docs/30-design/API-Spec.md`（仅导航）、`docs/30-design/adr/ADR-014-stripe-one-time-payments.md`；`docs/deployment/README.md`。
- Create: `docs/30-design/adr/ADR-015-stripe-recurring-subscriptions.md`。

**Interfaces:**
- Consumes: 已实现模型／生成API、Tasks 2～10 的实际行为；delta是行为正本。
- Produces: ADR-015解释账单权益／建单幂等／门户边界，ADR-014标明被取代并保留历史；术语只在Glossary定义。Data-Model记录实体关系，不重复字段契约。

**FR:** FR-SYS-173～178、201～210、012、030。

- [ ] 阅读并保留现有未跟踪User-Manual和已修改deployment内容，仅更新计费相关段落，不覆盖他人文档。核对没有仍宣称“新购买不自动续费”或“取消订单等于取消自动续费”的当前说明。
- [ ] 更新产品与术语、架构实体图和新ADR，明确立即起算、旧权益重叠、paid-through与整体覆盖、失败无宽限、历史one_time边界及无新退款能力。
- [ ] 更新部署前置：使用真实账户已核验的默认门户配置；启用Task 4事件及旧checkout／refund／dispute事件；必须检查账户mode与Price。只说明人工配置步骤，不执行Stripe写操作、不写凭据。
- [ ] 核对所有引用有效、生成API与实现一致；产品版本历史不包含测试条数／部署哈希。前置change未同步INFO仍保留，不为消除提示修改旧delta。

### Task 12: 回归、实际浏览器与审查交接

**Files:**
- Create: `openspec/changes/stripe-recurring-subscriptions/verification.md`。
- Temporary only: `temp/stripe-recurring-subscriptions/` 中的本地模拟运行入口、日志、截图和构建产物；不把Fake实现加入生产入口。

**Interfaces:**
- Consumes: 全部任务、delta AC及原计费／订单契约。
- Produces: AC→测试→实际结果／未覆盖项映射；审查发现与处置；明确区分模拟验证、真实付款验收和部署状态。

- [ ] 在受保护本地测试目标按顺序跑新增recurring／portal、现有payment*、billing*、subscription_expiry和相关tenancy／权限／metering测试，再跑API全套。单元 `./.venv/Scripts/python.exe -m pytest tests/unit -q`；集成使用完整TEST_DB配置与REQUIRE_INTEGRATION=1。记录原有失败与新增失败，不绕过guard、不用skip充当通过。
- [ ] 在services/api运行 `uv run ruff check app tests`；根运行 `pnpm generate:api-client`、api-client lint/tests、三个应用各自完整test／lint／`exec tsc --noEmit -p tsconfig.json`。不使用会误包含现有无关monitor工作的递归全仓命令代替范围明确的验证。
- [ ] 三应用分别 `pnpm --filter @saiflow/<app> exec vite build --outDir ../../temp/stripe-recurring-subscriptions/build/<app>`，要求退出0；原编译／构建失败必须记录并解决相关原因。
- [ ] 启动真实Vite页面：web-pc5174、Mini5173、admin5175。后端如需启动，仅用受保护local-dev目标和明确注入的FakeStripeGateway；验证无真实Stripe凭据／调用，不直接继承生产或远端环境。admin现有proxy指向8000，与local API8010不同，浏览器模拟或临时Vite配置放temp处理，不改生产配置迁就测试。
- [ ] 在浏览器实际操作：月／年确认、初付、续费成功与失败、预约取消返回、同期旧权益更长、同步失败重试、重复开通阻断、切换租户／登出迟到响应、旧订单查询／不能续付／安全取消、未设价申请；PC／Mini三语及320／390px、后台双语和不可编辑Stripe周期。用本地模拟响应驱动UI并检查console／network，截图入temp；测试须覆盖真实组件操作，不能以类型检查代替。
- [ ] 浏览器或测试库不可用时在verification明确写“未验证”及阻塞原因，不声称特性完成；模拟不能证明真实Stripe门户展示／支付方式／签名部署已验收。真实付款验收由负责人在另行授权的正确mode账户执行，不能在本轮代为扣款。
- [ ] 运行 `openspec validate stripe-recurring-subscriptions --strict`、`git diff --check`，确认新增FR／AC都有证据。payments及FR183／186主规格缺失的前置sync提示不等于归档就绪。
- [ ] 使用 `requesting-code-review` 审查事务／幂等窗口、付款证明、租户隔离、取消与历史回归；按 `receiving-code-review` 验证反馈，相关修正重跑测试。没有授权不提交／推送／部署／归档。

## 覆盖与检查点

| 需求 | 实施任务 |
|---|---|
| FR-SYS-173、174、030 | 2、7、8、11 |
| FR-SYS-175 | 2、3、9、10 |
| FR-SYS-176、204 | 1、3、4、5 |
| FR-SYS-177、178、201、012 | 1、4、5、7 |
| FR-SYS-180 | 7、8、9、10 |
| FR-SYS-182 | 2、5、6、8 |
| FR-SYS-194、195、205 | 3、5、9、10 |
| FR-SYS-202、203 | 1、3、6、9、10 |
| FR-SYS-206、207 | 4、6、7、8、9、10 |
| FR-SYS-183、208 | 9 |
| FR-SYS-053、209 | 10 |
| FR-SYS-186、210 | 8 |
| 原FR-SYS-032／034／184／185／187／199及免费额度／计量 | 5、7、9、10、12回归 |

- **方案审阅点：** 按AI-WORKFLOW §2，负责人审阅本计划的实体、接口、默认门户配置选择、创建恢复／锁顺序及任务拆分后进入代码实施。已确认业务政策不重新提问。
- **实现检查点：** Tasks 1～7完成后先核验数据库和外部支付安全证据，再推进客户端；任务失败先定位，不跳过安全测试。
- **完成审阅点：** Task 12的验证记录与代码审查完成后交付；任何真实账户配置、付款验收、部署、提交、同步／归档仍需对应范围授权。
