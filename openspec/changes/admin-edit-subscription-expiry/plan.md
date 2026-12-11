# 后台修改套餐最终到期日 — 实施计划

> 在主会话中按任务执行，使用 `executing-plans` 与 `test-driven-development`，依次验证测试先失败、实现后通过。复选框只在取得验证证据后勾选。

**目标：** 平台管理员能修改个人租户或组织的套餐最终到期日；管理端可查修改记录，PC 与 LINE Mini 显示续费或调整后的最终到期日。

**架构：** 从当前有效订阅计算连续覆盖；到期日修改与现有订阅开通共用租户事务锁，只就地更新最后一段。独立的到期日变更记录以操作日志 ID 关联审计事件，两者与订阅修改一并提交。用量 API 增加最终到期日，当前段的时间和配额含义保持不变。

**技术栈：** FastAPI、SQLAlchemy Async、PostgreSQL、Alembic、OpenAPI TypeScript、React Query、Ant Design、Vitest。

**规格：** [变更提案](./proposal.md)；[计费](./specs/billing/spec.md)（FR-SYS-033、188–190）、[管理端](./specs/web-admin/spec.md)（FR-SYS-191）、[Web PC](./specs/web-pc/spec.md)（FR-SYS-192）、[LINE Mini](./specs/line-mini/spec.md)（FR-SYS-193）。

## 全局约束

- 只调整最后一段的结束时间；允许在最后一段内缩短，但不移除整段已付款续费；不退款、不改套餐档位、周期、配额或支付订单，不改提醒策略。没有有效订阅时不能修改，原「设定订阅」功能保留。
- 后台接口只接受平台管理员会话，写操作必须通过现有 CSRF 校验；不借用客户或组织 owner 的权限（FR-SYS-189、NFR-SEC-003）。沿用操作日志完整性保护（FR-SYS-003、NFR-SEC-004）。管理端支持中英文，客户侧沿用现有语言和曼谷时区。
- 遵循 STD-005/006。Python 命令从 `services/api/` 执行；集成测试仅在通过现有 guard 的本地环回、专用可清理数据库运行（`saiflow_test_*`，`REQUIRE_INTEGRATION=1`）。临时产物放仓库根 `temp/`；`legacy/` 不改。
- 当前仅评审计划。获准后只做本地实现及验证；不操作 TEST 数据、不做真实付款、提交、推送、部署或归档。后续如需执行这些操作，另行授权。

## 评审重点

1. 新日期接上原本不连续的后续订阅时，如果重算结果晚于确认框里的新日期，应拒绝而不是悄悄保存成更晚的日期（任务 2 的 `test_rejects_expiry_that_would_connect_to_a_later_end`）。若后续段结束不晚于所选日期，则可保存，后续段本身不改。此边界随计划一并评审，确认后先补入 FR-SYS-189 的条文和验收场景，再实施。
2. 并发操作使最终到期日仍相同、但最后一段换了，旧确认不能落到另一段上（任务 2 的 `test_expiry_rejects_same_date_different_subscription`）。
3. 操作日志或变更记录任一步失败时，三项写入都不得落库；同一段的后续调整不能覆盖旧记录（任务 2）。
4. 原到期日含时区与秒数时，表单应按曼谷时间预填，同时保留服务端返回的原时间戳用于并发比较，不能用格式化后的文案回传（任务 3）。
5. 切换租户、访问已到期租户或只有未来订阅的租户时，不得显示上一租户的最终到期日或修改入口（任务 1、3、4、5）。

---

### 任务 1：计算连续覆盖与返回用量（FR-SYS-188、FR-SYS-033）

**文件：** `services/api/app/services/subscription_service.py`、`services/api/app/services/metering_service.py`、`services/api/app/schemas/billing.py`；测试在 `services/api/tests/integration/test_billing_subscriptions.py` 与 `test_billing_metering.py`。

**接口：** `final_coverage(periods: Sequence[Subscription], now: datetime) -> SubscriptionCoverage | None`，结果包含 `last: Subscription` 和 `other_ends_at: datetime | None`（其余已纳入段的最晚结束时间）；`UsageOut.final_ends_at: datetime | None`（顶层、必有字段）。

- [ ] **写失败测试。** `test_usage_returns_continuous_renewal_expiry` 固定在 12/11，种入 11/21–12/21、12/10–12/17 和已付款的 12/21–1/21，断言 `plan.ends_at == 12/17`、`final_ends_at == 1/21`、原配额和免费额度不变。`test_usage_excludes_gap_and_future_only_coverage` 断言 12/31 与 2/01 之间的缺口不跨越；无订阅、仅有未来段和已过期三种情况均为 `final_ends_at is None`。加同结束时间、不同开始时间与完全相同时间的最后一段选择测试。
- [ ] **验证 RED。** 运行 `REQUIRE_INTEGRATION=1 uv run pytest -q tests/integration/test_billing_subscriptions.py tests/integration/test_billing_metering.py`。预期：缺少最终到期日或连续覆盖逻辑导致新增断言失败；不是数据库不可用。
- [ ] **实现。** 以 `starts_at <= now < ends_at` 判断有无有效段。只考虑结束时间晚于 `now` 的段，按开始时间顺序向后合并，接点等于当前覆盖结束时间也纳入；最后一段按 `(ends_at, starts_at, id)` 最大值确定。用同一 `now` 和同批订阅段派生 `usage()` 中的当前段和最终到期日，保留当前档位、周期、已结束段回退及 `plan.ends_at` 原义。不要改动提醒调度。
- [ ] **验证 GREEN。** 重跑 RED 命令，并运行 `uv run pytest -q tests/unit/test_reminder_rules.py`。预期：FR-SYS-188 与 FR-SYS-033 用例（包括既有 `test_member_sees_usage`、`test_non_member_usage_404`）及原提醒测试通过。

### 任务 2：到期日接口、变更记录与审计（FR-SYS-189、FR-SYS-190）

**文件：** `services/api/app/models/{billing,__init__}.py`、`services/api/app/services/{subscription_service,audit_service}.py`、`services/api/app/schemas/billing.py`、`services/api/app/routers/admin_billing.py`；新增 `services/api/alembic/versions/0033_subscription_expiry_changes.py`（先在实施工作区用 `uv run alembic heads` 复核，若 head 已变化，使用下一实际编号，不产生分叉）；测试新增 `services/api/tests/integration/test_subscription_expiry.py`，并更新 `test_migrations.py`。更新 `docs/30-design/Data-Model.md` 的实体关系及版本历史；生成 API 契约与客户端类型。

**接口：** 使用任务 1 的 `final_coverage`。`GET /api/v1/admin/tenants/{tenant_id}/subscription/expiry`（`adminGetSubscriptionExpiry`）返回 `SubscriptionExpiryOut { final_ends_at: datetime | None, subscription_id: int | None }`；未生效两者均为 `null`。同路径 `PUT`（`adminSetSubscriptionExpiry`）接收 `SubscriptionExpiryIn { expected_ends_at: str, expected_subscription_id: int, ends_at: str }`，成功返回同一输出类型。现有 `GET /subscriptions` 每项改用 `AdminSubscriptionOut`（保留 `SubscriptionOut` 原字段，另含 `expiry_changes: list[SubscriptionExpiryChangeOut]`，子项为 `audit_log_id`、`old_ends_at`、`new_ends_at`，按日志 ID 升序）。现有 `PUT /subscription` 输出不变。

- [ ] **写失败测试。** `test_extend_existing_last_subscription` 用 1/21 → 2/10 断言只改最后一段；`test_shorten_inside_last_paid_subscription` 用 1/21 → 1/10 断言 12/21 开始的已付款段仍存在，其他段不动。`test_invalid_expiry_leaves_periods_unchanged` 覆盖 12/15、等于最后一段开始、当前或过去、早于另一已纳入段末尾、缺字段及无时区；均检查 400 字段错误（缺失或无效的并发字段报对应字段）。`test_rejects_expiry_that_would_connect_to_a_later_end` 以 12/31 当前到期、2/01–3/01 排队为例，选 2/10 应拒绝，选 3/05 可成功且不改后续段。`test_expiry_requires_active_admin_and_csrf` 覆盖未知租户 404、无有效订阅 409 `subscription_inactive`、普通用户/组织 owner/无 CSRF 不可写且不可读取后台记录（无 CSRF 限写请求）。
- [ ] **补并发、数据保留与续费测试。** `test_expiry_rejects_stale_date_after_renewal`：1/21 的确认遇到 2/21 的最新到期日，409 `expiry_changed`，无写入；`test_expiry_rejects_same_date_different_subscription`：只换尾段 ID 也 409。`test_expiry_changes_keep_each_audit_record` 验证两次变更均写入明细、操作日志引用订阅段、操作者与时间可查询且哈希链正常；`test_failed_expiry_record_rolls_back_entire_edit` 注入明细落库失败后从独立会话读取，旧订阅、日志、明细均不变。`test_same_plan_renews_after_edited_expiry` 对 2/10 后的同档、无排队缺口场景覆盖后台设定、申请审批、模拟已核实支付共用的顺延行为。增加受保护的默认 Kinder 变更后用户不可硬删除、应用账号不能改/删变更历史、无数据可迁移往返、有数据拒绝降级的用例。
- [ ] **验证 RED。** 运行 `REQUIRE_INTEGRATION=1 uv run pytest -q tests/integration/test_subscription_expiry.py tests/integration/test_migrations.py`。预期：新增接口或新表及其行为尚不存在。
- [ ] **实现迁移及审计。** `subscription_expiry_changes`：以 `audit_log_id` 为主键及 `audit_log.id` 外键，保存 `tenant_id`、`subscription_id`（外键及索引）和 `old_ends_at`、`new_ends_at`（有时区）。操作者、时间和结果从关联日志取，不复制。运行账号只读与追加；使用现有 PostgreSQL 追加保护方式，拒绝改、删、清空；有记录时禁止降级删除证据。保留用户删除的既有受保护计费历史边界。让 `audit_service.record` 返回已 flush 的日志对象以取得 ID；不要改变哈希算法、日志表或既有调用方的提交行为。
- [ ] **实现接口。** `set_final_expiry(db, *, tenant_id: int, expected_ends_at: datetime, expected_subscription_id: int, ends_at: datetime, admin_id: int) -> Subscription`：先取现有 `TENANT_LOCK`，重新读取租户和订阅段后校验。按同一时刻比较带时区的日期，先判无有效订阅，再判旧时间与尾段 ID。先校验 `ends_at > now`、`ends_at > last.starts_at`、`ends_at >= other_ends_at`（若存在），按相同规则预演是否会接上更晚的后续段；违反时返回 `ends_at` 字段错误。通过后仅更新最后一段 `ends_at`，补写 `subscription.expiry_set`（目标 `subscription`，ID 为所改段 ID）和一条明细；日期没变时直接返回，不产生修改记录。以 `FOR KEY SHARE` 锁定父租户行需先于修改订阅和获取审计链锁，避免与租户删除反向等待。路由统一提交一次，失败整体回滚。历史以租户过滤批量读取记录，不逐段查询。
- [ ] **验证 GREEN 并生成契约。** 重跑 RED 命令，再运行 `REQUIRE_INTEGRATION=1 uv run pytest -q tests/integration/test_billing_subscriptions.py tests/integration/test_billing_applications.py tests/integration/test_payment_webhooks.py tests/integration/test_audit_log.py tests/integration/test_admin_users_line.py`。预期：迁移单 head、追加与回滚验证通过、三条续费路径与旧操作日志无回归。仓库根运行 `pnpm generate:api-client` 和 `pnpm --filter @saiflow/api-client lint`；预期管理端和用量类型更新、接入专用 API 无变化。

### 任务 3：管理端查看、编辑与回顾（FR-SYS-191）

**文件：** `apps/web-admin/src/pages/TenantBillingPage.tsx`、`apps/web-admin/src/services/organizations.ts`、`apps/web-admin/src/i18n/{zh,en}.ts`；测试 `apps/web-admin/src/pages/{organizations,people}.test.tsx`。

**接口：** 使用任务 2 的生成类型；`organizations.subscriptionExpiry(id)`、`organizations.setSubscriptionExpiry(id, body)` 与独立的 `orgKeys.subscriptionExpiry(id)`；已有订阅历史查询继续使用 `orgKeys.subscriptions(id)`。

- [ ] **写失败测试。** 从个人入口用 1/21 → 2/10：预填曼谷日期和时间，确认框显示旧值、新值；只在确认后发一次 PUT；使用原有时间戳与段 ID，刷新后显示新到期日及同段全部调整记录。组织入口覆盖取消不请求；400 `ends_at` 显示在输入框下；409 `expiry_changed` 提醒刷新并显示 2/21，不自动重试；409 `subscription_inactive` 或切租户时隐藏旧入口。中英文覆盖标题、确认、字段提示、历史与操作日志动作名。
- [ ] **验证 RED。** 运行 `pnpm --filter @saiflow/web-admin exec vitest run src/pages/organizations.test.tsx src/pages/people.test.tsx`。预期：当前无最终到期日和编辑入口。
- [ ] **实现。** 在既有「订阅与预占」页增加最终到期日区域，不改两条入口。复用可输入时分秒的日期控件与 `ConfirmButton`；提交的预期时间和尾段 ID 来自打开编辑时的快照，不能从刷新后的页面值重新取。保存成功或 409 时刷新到期日和历史；原「设定订阅」保存后也刷新这两项。失效时保留原功能，不展示陈旧日期。日期和历史统一按曼谷时区展示。
- [ ] **验证 GREEN。** 重跑 RED 命令。预期：个人和组织、取消、错误提示、刷新、双语，以及既有设定订阅和额度预占测试通过。

### 任务 4：PC 首页与套餐页（FR-SYS-192）

**文件：** `apps/web-pc/src/billing/UsageCard.tsx`；测试 `apps/web-pc/src/pages/billing.test.tsx`，需要时更新用量测试夹具。

**接口：** 使用任务 1、2 生成的 `UsageOut.final_ends_at`（有效期）；`plan.ends_at` 只继续用于历史失效显示。保持各租户独立的 `useUsage` 查询。

- [ ] **写失败测试。** 同时返回当前段 12/17、最终到期日 1/21，首页和「套餐」页均显示 1/21、不显示 12/17；切至组织并刷新后显示新到期日 2/15。无套餐及已过期原有内容不变。
- [ ] **验证 RED。** 运行 `pnpm --filter @saiflow/web-pc exec vitest run src/pages/billing.test.tsx`。预期：现有用量卡仍显示当前段 12/17。
- [ ] **实现并验证 GREEN。** 仅调整共享用量卡的数据来源，保留现有配额、错误与空状态；重跑 RED 命令，预期两处日期及原测试通过。

### 任务 5：LINE Mini 首页与套餐页（FR-SYS-193）

**文件：** `apps/line-mini/src/features/scan/ScanHomePage.tsx`、`apps/line-mini/src/features/billing/{PlansPage,UsageCard}.tsx`；测试 `apps/line-mini/src/features/shell.test.tsx`、`apps/line-mini/src/features/billing/billing.test.tsx`，需要时更新用量测试夹具。

**接口：** 使用任务 1、2 生成的 `UsageOut.final_ends_at`，活跃日期及首页「即将到期」天数都从该值派生。

- [ ] **写失败测试。** 首页和「套餐」页得到当前段 12/17、最终到期日 1/21 时显示 1/21，且 12 月不会提前显示续费提醒；对组织切换和已修改为 2/15 后的重开/首页刷新验收。无有效套餐的空态或已到期文案不变。
- [ ] **验证 RED。** 运行 `pnpm --filter @saiflow/line-mini exec vitest run src/features/shell.test.tsx src/features/billing/billing.test.tsx`。预期：首页仍用 12/17，套餐页没有最终到期日展示。
- [ ] **实现并验证 GREEN。** 首页日期及同一张卡的剩余有效天数使用最终到期日；套餐页在有效租户路径复用既有 `UsageCard` 并读取同一租户用量，不改档位卡及支付互动。重跑 RED 命令，预期两处展示与原测试通过。

### 任务 6：联调、回归与交付评审

**文件：** `openspec/changes/admin-edit-subscription-expiry/verification.md`；只记录实际运行的 AC、命令、结果、未验证项，不写入产品文档。

**接口：** 任务 1–5 的新增与既有行为；对照本变更全部 delta specs。

- [ ] **全量验证。** `services/api/` 执行 `REQUIRE_INTEGRATION=1 uv run pytest`、`uv run ruff check .`；仓库根执行 `pnpm test`、`pnpm lint`，对 `web-admin`、`web-pc`、`line-mini` 分别执行 `pnpm --filter @saiflow/<app> exec tsc --noEmit -p tsconfig.json`，并运行 `openspec validate admin-edit-subscription-expiry --strict`、`git diff --check`。预期：功能、集成、检查和规格全通过；如有失败或跳过，明确记录。
- [ ] **浏览器联调。** 启动本地 API 和三应用开发服务器，使用隔离测试账号与订阅样本；在管理端走通个人和组织入口、确认/取消、冲突刷新、查看订阅历史及过期租户；在 PC、LINE Mini 的首页和套餐页看到 1/21 而非 12/17，后台改为 2/15 后刷新看到新日期。核对控制台和网络没有新增错误；不能实测的场景注明，不当成通过。不使用 TEST 或真实付款。
- [ ] **审查。** 逐条把 AC 映射到实际证据，重点审查事务锁顺序、日志链未变化、数据删除与迁移保护、全量用量兼容。负责人先确认本计划中的接口、迁移和日期边界，再开始实施；实施后审阅验证记录，提交或部署仍须另行授权。
