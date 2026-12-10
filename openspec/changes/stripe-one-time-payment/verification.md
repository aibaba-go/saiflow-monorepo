# Stripe 一次性在线支付验证记录

日期：2026-12-10。对应 [plan](plan.md) 与 [delta specs](specs/payments/spec.md)。本文按历史实施和交付阶段保留证据，当前取消功能的结果与边界以末尾“本地取消增量验收”为准；此前发布不包含本次取消增量。

## 状态与授权边界

- 最终后端全量 **2,326 项通过**（956.68s，退出码 0）；支付、迁移与计费专项 **141 项通过**；前端工作区全量 **1,249 项通过**；Ruff、OpenSpec 严格校验、前端构建通过。
- 首次后端全量 **2,325 passed / 1 setup error**（中断遗留临时表）；第二次 **2,325 passed / 1 failed**（既有监控测试抢在第二心跳注册前断言）。前者正常清理后单例通过；后者受控延迟 RED→GREEN，仅修正测试等待真实心跳入库，监控/查询 **24 项通过**；第三次完整运行 **2,326 passed**，不是合并补跑结果。
- 本地 Chrome 受控模拟流程通过；未验证真实 Stripe 账户、真实付款或公网 Webhook。用户给出的 URL 只作为模拟输入，未声称其实际 `livemode`、金额、币种或账户归属已核实。
- 保持 develop，保留用户已有改动；未提交、推送、部署或归档，未读取实际支付凭据或修改外部 Stripe 配置。
- 凭据只在服务器环境变量文件与 GitHub Secrets 中；测试仅使用固定假凭据。临时产物位于仓库根 `temp/`，`legacy/` 未修改。

## 命令与结果

Python 命令均在 `services/api/` 执行。真实本地 PostgreSQL 的目标为 `127.0.0.1:55449 / saiflow_test_stripe`，经既有 `tests/db_target_guard.py` 保护。此集群专用于本次测试，不指向服务器或共享数据库。集成测试不并行争用此数据库。

```bash
TEST_DB_HOST=127.0.0.1 TEST_DB_PORT=55449 TEST_DB_NAME=saiflow_test_stripe \
TEST_DB_USER=postgres TEST_DB_PASSWORD=local REQUIRE_INTEGRATION=1 \
NO_PROXY= no_proxy= .venv/Scripts/python.exe -m pytest \
  tests/integration/test_payment*.py tests/integration/test_billing*.py \
  tests/integration/test_migrations.py tests/unit/test_stripe_gateway.py \
  tests/unit/test_billing_time.py -q
```

结果：**141 passed in 89.23s**；完整输出 `temp/stripe-backend-final-focused-all.log`。覆盖全部支付文件、全部计费集成测试、迁移及相关单元测试，没有跳过集成测试。

同样的环境前缀执行 `.venv/Scripts/python.exe -m pytest -q`：首次 **2,325 passed / 1 error in 953.61s**，输出 `temp/stripe-backend-complete.log`；第二次 **2,325 passed / 1 failed in 964.66s**，输出 `temp/stripe-backend-complete-recheck.log`；第三次完整运行 **2,326 passed in 956.68s (0:15:56)**，退出码 0，输出 `temp/stripe-backend-complete-final.log`。前两次失败与修正详情见下方记录；最终通过证据是第三次独立全量，不是通过数或单例补跑相加。此前旧代码状态下的全量运行被主动停止，不能算通过。

```bash
.venv/Scripts/python.exe -m ruff check app tests alembic
.venv/Scripts/python.exe -m ruff format --check \
  app/integrations/stripe.py app/models/payment.py app/repositories/payment_repo.py \
  app/routers/payments.py app/routers/admin_payments.py app/schemas/payment.py \
  app/services/payment_link_service.py app/services/payment_order_service.py \
  app/services/payment_webhook_service.py alembic/versions/0030_stripe_payments.py \
  tests/integration/fake_stripe.py tests/integration/test_payment_links.py \
  tests/integration/test_payment_orders.py tests/integration/test_payment_webhooks.py \
  tests/integration/test_migrations.py tests/unit/test_stripe_gateway.py
```

结果：`All checks passed! / 16 files already formatted`；输出 `temp/stripe-backend-final-ruff.log`。

仓库根执行以下命令。使用当前已安装的 pnpm 入口，避免根脚本二次调用未在 PATH 中的 pnpm：

```bash
PATH="/c/Program Files/nodejs:$PATH" "C:/Program Files/nodejs/node.exe" \
  "C:/Users/fengjiang/AppData/Local/npm-cache/_npx/b459ee211a1a5fd9/node_modules/pnpm/bin/pnpm.cjs" --no-bail -r test
PATH="/c/Program Files/nodejs:$PATH" "C:/Program Files/nodejs/node.exe" \
  "C:/Users/fengjiang/AppData/Local/npm-cache/_npx/b459ee211a1a5fd9/node_modules/pnpm/bin/pnpm.cjs" -r lint
PATH="/c/Program Files/nodejs:$PATH" "C:/Program Files/nodejs/node.exe" \
  "C:/Users/fengjiang/AppData/Local/npm-cache/_npx/b459ee211a1a5fd9/node_modules/pnpm/bin/pnpm.cjs" -r build
PATH="/c/Program Files/nodejs:$PATH" openspec validate stripe-one-time-payment --strict
git diff --check
```

| 验证 | 实际结果 | 输出 |
|---|---|---|
| 后端完整 pytest | **2,326 passed in 956.68s**，退出码 0 | `temp/stripe-backend-complete-final.log` |
| api-client / ui / LINE Mini / admin / web-pc 全量测试 | 5 / 210 / 447 / 224 / 363，共 **1,249 通过**，退出码 0 | `temp/stripe-frontend-complete.log` |
| 新支付界面专项 | PC 17、admin 5 通过，已包含在全量中 | `temp/stripe-pc-final-focused.log`、`temp/stripe-admin-coverage.log` |
| 前端 lint | 退出码 0，0 错误，3 个已有警告 | `temp/stripe-frontend-final-lint.log` |
| 全量 build | 三个应用均构建完成，退出码 0；有 Vite 大 chunk 提示 | `temp/stripe-frontend-final-build.log` |
| OpenSpec | `Change 'stripe-one-time-payment' is valid` | `temp/stripe-openspec-final.log` |
| diff 空白检查 | 退出码 0 | 命令结果 |

已有 lint 警告：`apps/line-mini/src/features/reports/ReportDetailPage.tsx:64`、`apps/web-pc/src/pages/ReportDesignPage.tsx:173`、`apps/web-pc/src/pages/ReportViewPage.tsx:55` 的 `useCallback` 多余 `detail.tenant_id` 依赖。未夹带无关清理。

## AC → 自动化证据

已用脚本核对本 change 的 48 个新增 AC 均有映射，缺失 0。下列后端 AC 均在上述 141 项专项中通过。Stripe 返回值由 FakeStripeGateway 模拟，但数据库、事务、锁、约束与 HTTP 权限检查使用真实 PostgreSQL 和实际应用路由。`L/O/W` 分别表示 `services/api/tests/integration/test_payment_links.py`、`test_payment_orders.py`、`test_payment_webhooks.py`；`U` 表示 `services/api/tests/unit/test_stripe_gateway.py`。

| AC | 测试证据 | 结果 / 未覆盖边界 |
|---|---|---|
| AC-FR-SYS-173-01 | L `test_live_price_and_invalid_links` | 停用、非一次性、数量、多项、可变数量、不存在链接被拒绝，旧配置保留 |
| AC-FR-SYS-173-02 | L `test_shared_test_link_and_clear`；O `test_link_replacement_preserves_old_order_snapshot` | 替换只影响新订单；清除后下单 409；数据库旧快照不变 |
| AC-FR-SYS-173-03 | L `test_shared_test_link_and_clear` | 默认完成页保存并标记警告；正确占位符设置消除警告 |
| AC-FR-SYS-173-04 | L `test_admin_only_and_missing_configuration` | 客户配置后台链接 401 |
| AC-FR-SYS-174-01 | L `test_shared_test_link_and_clear` | 同一 2000 USD 假链接保存到 Kinder 年、Starter 月/年；不代表真实链接属性已核实 |
| AC-FR-SYS-174-02 | L `test_live_price_and_invalid_links` | 59900 THB 正式月链接通过；年价不一致拒绝 |
| AC-FR-SYS-175-01 | O `test_pending_application_and_upgrade` | 有效期跨档在线支付 409，不建立订单；既有申请回归通过 |
| AC-FR-SYS-175-02 | O `test_pending_application_and_upgrade` | 待审批时选项为空，下单 409，无订单 |
| AC-FR-SYS-175-03 | O `test_removed_link_returns_conflict_and_permissions` | 无权限成员 403，游客 401，无权限列表拒绝 |
| AC-FR-SYS-176-01 | O `test_create_and_expiry` | 201、待支付、租户/发起人、金额及随机引用 |
| AC-FR-SYS-176-02 | O `test_unavailable_or_changed_price_no_order` | 正式价格改动后下单拒绝，无订单 |
| AC-FR-SYS-176-03 | O `test_create_and_expiry`、`test_admin_filters_displayed_expiry` | 25 小时订单显示过期，后台 expired/pending 筛选一致 |
| AC-FR-SYS-177-01 | W `test_paid_and_duplicate_and_late_expiry`、`test_recheck_concurrent_resolve_and_retry` | 重复事件、不同成功事件及并发重查只开通一次 |
| AC-FR-SYS-177-02 | W `test_delayed_and_signature_failure`；U `test_signed_event` | 无效/缺失/过时签名拒绝；无效通知不入库 |
| AC-FR-SYS-177-03 | W `test_processing_failure_keeps_receipt`、`test_database_failure_rolls_back_activation_but_keeps_receipt` | API 与数据库异常均保留独立收据；插入后的数据库失败回滚订阅，重试一次开通 |
| AC-FR-SYS-178-01 | W `test_paid_and_duplicate_and_late_expiry` | 实际开始/结束相差一个日历月，来源 online_payment，系统操作者 |
| AC-FR-SYS-178-02 | W `test_same_plan_year_renewal_and_refund_before_payment`；既有 billing subscriptions | 同档按年接原结束时间，既有默认日期/排期规则回归通过 |
| AC-FR-SYS-178-03 | W `test_delayed_and_signature_failure` | Stripe 未到账时 confirming，无开通；随后成功开通 |
| AC-FR-SYS-178-04 | W `test_paid_and_duplicate_and_late_expiry` | 已开通不被迟到过期通知改变 |
| AC-FR-SYS-179-01 | W `test_mismatch_never_activates` | 金额、币种、livemode、链接不符均待人工，不开通 |
| AC-FR-SYS-179-02 | W `test_rule_change_unknown_and_refund` | 管理员期间改高档后，付款只转人工，已有订阅不变 |
| AC-FR-SYS-179-03 | W `test_rule_change_unknown_and_refund` | 无引用付款记录为无租户异常，不猜租户 |
| AC-FR-SYS-179-04 | W `test_partial_refund_and_dispute_preserve_subscription`、`test_recheck_concurrent_resolve_and_retry`、`test_recheck_detects_lost_refund_or_dispute_notification` | 全额/部分退款及争议保留已有订阅；丢通知时通过当前 Charge 补查；付款首次处理前已退款也不自动开通 |
| AC-FR-SYS-180-01 | O `test_create_and_expiry`；W `test_paid_and_duplicate_and_late_expiry` | 本租户列表含状态、金额及订阅日期 |
| AC-FR-SYS-180-02 | O `test_customer_query_is_read_only_and_isolated` | 客户查询只读，不绑定 Session、不激活；跨租户 404 |
| AC-FR-SYS-181-01 | W `test_recheck_discovers_paid_session_after_unpaid_session`、`test_recheck_concurrent_resolve_and_retry` | 丢成功通知时连续重查两次只新增一段订阅 |
| AC-FR-SYS-181-02 | W `test_recheck_concurrent_resolve_and_retry` | 缺说明 400；填写后 resolved，订阅不变，之后重查不重开 |
| AC-FR-SYS-181-03 | O `test_removed_link_returns_conflict_and_permissions` | 客户调用 admin recheck/resolve 401 |
| AC-FR-SYS-182-01 | L `test_admin_only_and_missing_configuration`；U `test_missing_keys`；既有 `test_customer_catalog` | 无密钥时目录无选项，配置/下单/通知 503；线下申请仍 201 |
| AC-FR-SYS-182-02 | U `test_stripe_keys_are_masked`、`test_unavailable_is_sanitized`；W `test_paid_and_duplicate_and_late_expiry` | 设置、异常、配置响应与实际审计记录不含假凭据；未读取真实凭据 |
| AC-FR-SYS-182-03 | O `test_unavailable_or_changed_price_no_order`；U `test_unavailable_is_sanitized` | Stripe 不可用 503，无订单，异常信息不外露 |

前端证据位于 `apps/web-pc/src/pages/payments.test.tsx`（PC）与 `apps/web-admin/src/pages/payments.test.tsx`（A）；均在工作区全量中通过。

| AC | 测试证据 | 结果 / 未覆盖边界 |
|---|---|---|
| AC-FR-SYS-183-01 | PC `offers both Starter periods but keeps an unconfigured plan offline` | 两周期入口与未配置档位的线下申请并存 |
| AC-FR-SYS-183-02 | PC `confirms the server amount and test mode, retaining offline application`、`prevents duplicate payment creation while the request is pending`；Chrome | 金额/币种、测试标识、当前窗口跳转；进行中禁止重复 POST，失败保留页面 |
| AC-FR-SYS-183-03 | PC 参数化 permission / pending application 用例 | 两种不可支付情况均隐藏入口，申请状态仍显示 |
| AC-FR-SYS-184-01 | PC `shows manual handling alongside activated history` | 开通到期日与人工处理消息，曼谷日期格式 |
| AC-FR-SYS-185-01 | PC `polls from pending to activated and never posts activation`、`shows activated result with subscription dates without posting activation` | 自动从待支付变为开通，只发只读查询 |
| AC-FR-SYS-185-02 | PC `stops polling at sixty seconds without asserting payment failure` | 60 秒停止轮询并显示稍后查询，不误报失败 |
| AC-FR-SYS-185-03 | PC `preserves full return URL through login`；既有 auth 全量 | 完整 next URL 保留；真实 LINE 登录与 Stripe 返回串联未验证 |
| AC-FR-SYS-185-04 | PC `isolates payment result requests across organization switches`；Chrome unknown payment | 租户键隔离，404 不显示另一租户信息 |
| AC-FR-SYS-186-01 | A `configures and clears a monthly link and shows return warning`；Chrome | 保存前确认、链接与金额/测试标识、返回地址警告与清除 |
| AC-FR-SYS-186-02 | A `retains the old link and displays the rejected link field` | 错误在输入框下，配置不变 |
| AC-FR-SYS-186-03 | A `disables only payment link editing when Stripe is unconfigured` | 仅链接编辑禁用，原配额/价格编辑保留 |
| AC-FR-SYS-187-01 | A `filters manual payment orders by status`；W unknown payment；Chrome | 状态过滤、人工原因、Stripe 标识及无租户付款 |
| AC-FR-SYS-187-02 | A `rechecks and resolves a manual payment with required note`；W recheck；Chrome | 重查刷新；租户链接进入订阅与预占；online_payment 资源与生成 union 经全量构建 |
| AC-FR-SYS-187-03 | A `rechecks and resolves a manual payment with required note`；Chrome | 说明必填，确认后 resolved，服务端订阅不变 |
| AC-FR-SYS-012-09 | W `test_expired_personal_kinder_year_activation` | 过期个人 Kinder 按年恰为 12 日历月，online_payment |
| AC-FR-SYS-030-09 | L live-price / O create / PC confirmation | 本地只返回 Stripe 链接及已核实整数金额，不另行收费；**真实 Stripe 收取 599 THB 尚未验证** |
| AC-FR-SYS-034-03 | W `test_paid_and_duplicate_and_late_expiry` | admin 配置 → user 下单 → system 开通审计顺序及凭据不外露 |

补充边界：失败/过期终态与晚到成功、额外成功 Session 的重复付款保留、退款先于付款通知、数据库插入后失败、当前 Charge 的遗漏通知补查均有专项测试。en/th/zh 一次性支付引导及资源一致性包含在 PC 全量测试中。

## RED → GREEN 与最终修复

| 发现 | 可复现 RED | GREEN |
|---|---|---|
| 原订单/通知功能未实现 | `temp/stripe-orders-red.log`：13 项失败 | 最终支付专项及计费回归 141 通过 |
| 客户/后台支付 UI 未实现 | `temp/stripe-ui-red.log`、`temp/stripe-admin-red.log` | PC 17、admin 5 专项与前端全量通过 |
| 多 Session 重查与通知死锁 | `temp/stripe-locks-red-verified.log`：确定性 PostgreSQL DeadlockDetectedError | 每个 Session 独立提交后，`test_multi_session_recheck_does_not_deadlock_webhook` 包含在 141 通过中 |
| 原套餐引导仍称只可线下付款 | `temp/stripe-pc-guidance-red.log`：en/th/zh 3 失败 | 三语种文案及 17 项支付 UI 通过 |
| Session 未扩展当前 Charge | `temp/stripe-charge-red-verified.log`：缺少 `payment_intent.latest_charge` | `temp/stripe-charge-green.log`：6 单元测试通过；最终专项也通过 |
| 过期筛选遗漏及退款/争议通知丢失后重查误开通 | `temp/stripe-recovery-red.log`：7 个预期断言失败 | `temp/stripe-recovery-green.log`：7 通过；当前 Charge 的全额/部分退款/争议在开通前后都转人工 |

环境失败不计作有效 RED：继承的 NO_PROXY 含无法被 HTTPX 解析的 IPv6 项，第一次 Charge 单测因此报 InvalidURL；清空 NO_PROXY/no_proxy 后才取得上述真实断言 RED。另一次旧快照测试错误地索引客户 DTO 不提供的 link_id；改为数据库断言，不新增接口字段。

### 全量测试的临时环境恢复

- 首次最终全量唯一错误为 `tests/integration/test_integration_apps.py::test_duplicate_or_unpublished_grant_rejected` 的 fixture setup，不是用例断言失败：`test_sync_executor.py:24` 创建 `po_header` 时 `DuplicateTable`，目标为本次临时集群的 `saiflow_sync_test`。
- 此前为独占数据库而主动停止旧全量测试，未完成 `sync_conn` 的 finally 清理。该 fixture 只在 teardown 删除 public 表，首次重跑遇到遗留表；错误后的正常 teardown 已清理。
- 不改支付或同步业务代码，不手工 DROP，不重建数据库；同样环境单独执行上述用例，**1 passed in 2.52s**，输出 `temp/stripe-backend-environment-recheck.log`。
- 单例补跑不是全量通过证据；第二次完整运行不再出现遗留表错误，但遇到下述异步监控测试竞态。保留每次失败日志，不得为加速中断完整运行。

### 既有监控测试启动竞态（仅测试修正）

- 第二次全量唯一失败是 `test_integration_monitor.py::test_health_shows_backlog_and_unreachable_target_while_queries_succeed`：预期三个节点，实际只有 query-1 与 query-outage。该文件、query lifespan 与 heartbeat 生产代码此前均无本次修改。
- query lifespan 只创建心跳 task，启动完成并不保证两个后台心跳已提交。原测试立即查询并断言三个节点，单独执行监控文件时 **10 passed in 9.77s**，不能据此忽略全量失败。
- 临时 pytest 插件 `temp/stripe_slow_heartbeat.py` 仅延迟该用例的 query-2 心跳一秒；执行相同用例可稳定复现 **2 != 3**，输出 `temp/stripe-monitor-timing-red.log`。不访问外部服务，不伪造节点。
- 仅在原测试中限时五秒等待实际 IntegrationNode 集合为 query-1/query-2，之后再建立模拟故障节点；所有原断言不变，真实心跳未提交则超时失败。追溯 `FR-ENTRY-026 / AC-FR-ENTRY-026-03`，不修改同步或支付生产行为。
- 相同受控延迟用例 **1 passed in 3.90s**（`temp/stripe-monitor-timing-green.log`）；不加载插件的监控与查询文件 **24 passed in 30.83s**（`temp/stripe-monitor-final-focused.log`）。命令为相同数据库前缀，分别执行 `PYTHONPATH=../../temp .venv/Scripts/python.exe -m pytest tests/integration/test_integration_monitor.py::test_health_shows_backlog_and_unreachable_target_while_queries_succeed -p stripe_slow_heartbeat -q` 和 `.venv/Scripts/python.exe -m pytest tests/integration/test_integration_monitor.py tests/integration/test_integration_query_api.py -q`。
- 修正后 Ruff 全量检查与该文件格式检查通过；最终串行完整 pytest **2,326 passed in 956.68s**，退出码 0，见 `temp/stripe-backend-complete-final.log`。

## 浏览器证据

在本地 dev server `127.0.0.1:5178`（PC）与 `127.0.0.1:5179`（admin）运行实际页面，独立 Chrome profile 与 CDP 执行 `node temp/stripe-browser.cjs`。测试只拦截本地 API 为固定模拟响应；支付跳转目标也是本地结果页，没有真实 Stripe 付款或凭据上传。

`temp/stripe-browser-results.json` 五组均通过，`errors: []`：
1. 后台链接警告、确认清除。
2. 后台重新核对、说明必填、确认标记已处理。
3. 后台状态过滤。
4. 客户金额、测试支付确认、当前窗口跳转、开通结果。
5. 未找到支付的结果页。

截图：`temp/stripe-admin-link.png`、`temp/stripe-admin-orders.png`、`temp/stripe-pc-confirm.png`、`temp/stripe-pc-result.png`。早期截屏早于 CSS 动画完成，确认框缺失/半透明；等待动画与绘制帧后的截图及 `temp/stripe-pc-confirm-layout.json` 确认框 opacity=1、transform=none，已目视核实，无需修改产品代码。

## 主会话审查与裁决

主会话对权限、租户隔离、快照核对、幂等、锁序、退款、resolved、凭据、迁移及五项 Review Focus 作单独审查。尝试一次只读独立审查代理，工具明确返回 `Agent type 'general-purpose' is disabled via disallowedTools configuration`；未绕过配置或换渠道重试。本记录因此是作者自审，**不等同于独立审查**。

- Ruling: 使用主会话自审并公开独立代理禁用 — 不绕过当前权限配置 — 成本：缺少第二位审查者，后续合并前可由负责人另行审查。
- Ruling: 不执行 skill 的提交/分支/归档步骤，保持 develop — 用户明确禁止未经授权的提交、推送、部署或归档 — 成本：代码尚未进入仓库历史及 TEST，需之后授权。
- Ruling: 处理失败采用整体事务回滚，而非另设 savepoint — 通知收据先独立提交，随后订阅/订单/审计必须一起回滚，数据库异常不应被吞掉 — 成本：失败的这次处理整体重试；收据不丢失。
- Ruling: 管理员多 Session 重查逐会话提交 — 确定性测试证明跨 Session 持锁导致通知死锁；每次 reconcile 的开通仍原子 — 成本：后续 Session 失败时之前会话的核对已提交，可安全重试。
- Ruling: 不引入离线 Alembic SQL 生成能力 — 仓库 env 明确拒绝 `alembic upgrade head --sql`；改用受 guard 保护的真实本地升级、约束、降级/升级 roundtrip — 成本：无离线 SQL 产物，但不改变迁移框架。0030 已有在线支付订阅时降级拒绝已实测。
- Ruling: HTTP 测试归并到三份支付集成文件，不创建第二份 `test_payment_api.py` — 权限、CSRF、配置、客户/后台及通知路由在现有功能用例中验证 — 成本：按功能查证，而非独立 API 文件。
- Ruling: `reconcile(db, session, event_type)` 消费已由 gateway 重读的字典 — receive/recheck 负责读取 Stripe，单一核对函数集中规则 — 成本：内部签名不同于早期计划文字；边界调用和真实 SDK 参数已有测试。
- Ruling: API-Spec.md 保持导航，接口详情使用现有生成器产生的 openapi.json/schema.ts — 当前 `packages/api-client/scripts/generate.sh` 不生成 Markdown 端点详情，不能虚构第二份契约 — 成本：Markdown 只链接生成契约，调用字段以 OpenAPI 为准。

- Ruling: 修正既有监控测试的异步前置条件，不修改 query 生命周期或心跳生产逻辑 — 受控延迟复现证明原断言早于实际注册；按既有 AC 等待真实状态，而不是删除断言或制造数据 — 成本：该用例在启动较慢时最多等待五秒，真实心跳异常仍会失败。

Deferred minors：上述三个已有前端 lint 警告及 Vite chunk 提示不属于本次支付范围，未修改。两次后端全量失败与修正均保留记录，第三次完整运行已通过，本地实施与验证完成；真实 Stripe TEST 联调、独立审查及任何发布不在本次完成声明内。

收尾：使用 finishing-a-development-branch 流程核对最终完整结果和普通工作区。2026-12-10 负责人授权提交、推送 develop 并经 Actions 发布 TEST，由负责人进行真实 Stripe 支付联调验收；本次只提交支付相关文件，其他工作区改动保持未提交。不合并到其他分支、不部署生产、不归档。

## 真实 TEST 联调清单

1. 经 GitHub Actions TEST 发布，应用 0030 并确认 API-only 双密钥生效；不读取或回显密钥。实际 CI/部署结果在发布完成后补记。
2. 在真实 Stripe 账户确认给定链接可被当前密钥读取、一次性/固定数量，以及实际 livemode。**不能因为用户称它为测试链接便绕过正式链接的 THB/价格核对。**
3. 核对本环境 Webhook 路径、六种事件及 Payment Link 的返回占位符，确认签名密钥属于同一个目标与环境。
4. 经授权使用 Stripe 测试付款验证：创建订单 → Stripe 支付 → 公网签名通知 → 一段订阅 → 返回页；重复送达、丢通知后台补查、退款/争议人工处理。
5. 真实登录失效返回、跨租户查询与金额/币种标识由负责人验收。Production 另行授权并使用已验收的同一提交。

## Actions 发布门禁与既有规则测试拆分（2026-12-10）

- 支付代码提交 `8af4927b70a34c7431d97f6709a81b91bdd52ca9` 已推送 develop。CI [48435663053](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/48435663053) 首次及一次正常失败任务重跑均因同一既有前端用例 `pause, resume and disable submit the latest revision` 超过 15 秒而失败，未进入 TEST 部署。backend、contract、scripts、stack 均成功；首次后端为 **2326 passed in 739.17s**，支付前端用例均通过。未绕过门禁或修改 CI/CD。
- TEST 发布前实际三站健康为 200、数据库 ok，版本仍为 `f8a5db1a19f060e2071940df555eebc1c0294ccc`。本机 Python 读取公网超时，curl 对同一站点成功，后续检查使用 curl；不据此声称 TEST 故障。证据：`temp/stripe-release/test-before.log`。
- 定位：失败测试、规则页和 15 秒配置均未被支付提交修改；该测试在单个预算内执行三次完整菜单/确认/刷新交互。正常本地重跑规则文件 **17/17**，失败用例耗时 **1.864s**。受控为每次点击增加 1.7 秒延迟（仅 `temp/stripe-release/` 中的配置和 setup），原测试 **RED：超过 15000ms**，不是业务断言失败。
- 修正仅涉及 `apps/web-admin/src/pages/sync/rules.test.tsx`：拆成“暂停后恢复”和“恢复后停用”两个两步序列，保留所有状态、请求次数和 revision 4/5/6 的准确请求断言。相同延迟 **GREEN：2/2，26.74s**；不延长超时、不重试测试、不改生产 UI。对应 FR-ENTRY-010 的状态管理与版本冲突契约。
- Ruling: 拆分过长的组合测试而非扩大总超时 — 两条重叠状态序列仍分别证明刷新后采用最新 revision，受控延迟下每例少一次完整交互 — 成本：多一次初始渲染，前端总用例增加 1；不声称受控延迟能测量 GitHub runner 的实际 CPU 状态。
- 修正后完整 `pnpm -r test` **1250/1250**（api-client 5、ui 210、LINE 447、admin 225、PC 363）；admin lint 与 `git diff --check` 通过。日志：`rules-local-recheck.log`、`rules-timing-red.log`、`rules-timing-green.log`、`frontend-full-recheck.log`、`admin-lint-recheck.log`，均在 `temp/stripe-release/`。
- 此测试修正及本记录已作为独立后续提交 `8916f03ffc80f0ca1b388a9b362140316e8142ef` 推送 develop；后续正常 Actions 与 TEST 结果见下节，真实支付仍由负责人执行，生产与归档仍未授权。

## TEST 实际交付（2026-12-10）

- 精确交付版本：`8916f03ffc80f0ca1b388a9b362140316e8142ef`（包含支付代码 `8af4927` 与仅测试的后续修正）。[CI / TEST 48440063303](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/48440063303) 的 backend、frontend、contract、scripts、stack、test-deploy-gate 和 deploy-test / deploy 全部成功；TEST 部署于 **2026-12-10T00:45:24Z** 完成。
- 该精确版本 CI 后端 **2326 passed in 658.42s**；前端 **1250/1250**（api-client 5、ui 210、LINE 447、admin 225、PC 363）。lint、构建、生成契约与无凭据扫描通过。容器栈实际完成迁移至 0030，三站 smoke-check 与隔离恢复演练成功。
- TEST 部署日志确认业务库及同步库部署前备份上传，实际 **0029 → 0030**、服务重启、三站健康及版本检查成功，公网 5432 关闭。没有修改未提交的镜像清理脚本、CI/CD、服务器环境文件或任何凭据；回滚镜像使用部署流程保留的上一版本，不回退在线支付数据库。
- 发布后独立 curl 检查 PC/admin/LINE 的 `/api/v1/health` 均 **200、status=ok、database=ok、version 为上述完整 SHA**。PC 套餐与返回页、admin 套餐与支付订单页、LINE 首页均返回 200 text/html；这仅证明页面交付，不等于登录后业务或视觉验收。
- 未认证支付配置、后台订单、客户套餐/订单/返回结果接口均 **401 unauthenticated**。向公网 Webhook 提交一个无签名的空 JSON 返回 **400 payment_signature_invalid**，未创建订单或有效事件；说明双配置非空且本地验签拒绝路径可用，**不能据此证明密钥正确、账户可访问或实际 Stripe 通知签名匹配**。未读取、回显或使用真实应用/Stripe 密钥。
- 查询服务回归：经 TEST Caddy 连续六次 `/api/integration/healthz` 均 200，query-1/query-2 交替，各三次。未故意停止副本、未修改用户记录或执行真实付款。
- 发布及 HTTP 证据均在 `temp/stripe-release/`：`test-deploy.log`、`backend-ci-fixed.log`、`frontend-ci-fixed.log`、`stack-ci-fixed.log`、`test-after-health.log`、`test-payment-auth.log`、`test-webhook-unsigned.log`、`test-query-health.log`、`test-payment-pages.log`。
- 用户验收入口：PC https://dev-saiflow-app.aibaba.asia/plans ，后台 https://dev-saiflow-admin.aibaba.asia/plans （配置四档月/年链接）与 https://dev-saiflow-admin.aibaba.asia/payment-orders 。请从系统套餐页创建订单后跳转 Stripe，不直接打开裸链接付款；核对返回页、支付订单、一次性月/年订阅和通知重复投递不重复开通。链接实际 livemode/价格、六种事件、返回占位符及真实付款均待负责人验证。
- 本节发布后补记保持本地未提交，避免纯证据推送再次触发 TEST 部署、改变已验证版本。HEAD 与 origin/develop 均为交付 SHA；其他用户改动及两份产品手册草稿未提交。真实 Stripe/手机/视觉验收和独立审查仍开放；无生产发布、无归档。

## 本地复验：PC 与 LINE Mini 按周期分流（2026-12-10）

本节验证未提交的后续改动，不能引用上节的 TEST 发布结果作为证明。

| 范围 | 本次证据 |
|---|---|
| FR-SYS-032、175、176 | 隔离 PostgreSQL 上 `pytest` 运行 `test_billing_applications.py`、`test_billing_audit.py`、`test_payment_links.py`、`test_payment_orders.py`、`test_payment_webhooks.py`：**50 passed in 51.16s**。旧逻辑会接受已设价（含零价）的申请，并用仍保留测试链接的未设价周期建单；修正后分别返回 409，不产生记录。未设价可申请，先申请后设价仍能审批；有效期内不能用已设价的其他档位在线升级。未另外验证在价格已经清空后保存链接的操作。 |
| FR-SYS-183、184、053 | PC 定向 **29/29**；LINE 套餐、登录及共享对话框定向 **68/68**。已设价月、年发对应的订单请求；旧目录带未设价的链接仍仅开放申请。有价无链接或建单返回 409 不建线下申请。LINE 切换工作空间旧确认未关闭的回归由 RED 变为 GREEN，且不会提交旧确认、不会继续显示旧历史。 |
| FR-SYS-185、053 | PC 未登录时可以选择 LINE 或 PC 登录，保留同一 Session ID，不请求订单；LINE 显式登录保留编码后的 ID。两端结果只读、按当前租户查询；PC 验证 60 秒停止轮询不宣告付款失败，LINE 验证从待确认轮询到已开通并在切换租户后显示 404。 |
| 本地 Chrome | 两端运行真实开发服务，使用本地模拟 Stripe/API。共 **7 项**：两端创建年付订单并打开返回 URL；价格已配但无法付款时阻断，未设价月付成功才显示回执；PC 已登录查已开通，未登录可前往 LINE 或 PC 登录；LINE 接收同一 Session，结果只读、错误租户 404。无未捕获的浏览器异常。真机 `openWindow` 只用 LIFF 测试替身验证参数；浏览器中模拟了进入 LINE 的回跳参数，没有打开真实 LIFF。 |

- 最终 `pnpm --no-bail -r test` **1259/1259**（api-client 5、ui 210、LINE 455、admin 225、PC 364），退出码 0，见 `temp/stripe-routing-frontend-verified.log`。`openspec validate stripe-one-time-payment --strict`、Ruff 检查及改动的 Python 文件格式检查通过。工作区 lint 无错误，有三个已有报表 Hook 警告。PC、LINE、admin 的 TypeScript 检查与 Vite 生产构建通过，构建输出在 `temp/`。Vite 仍报告既有 chunk 大小提示。
- 证据均在仓库 `temp/`：`stripe-routing-backend.log`、`stripe-routing-api-full.log`、`stripe-routing-pc-regression.log`、`stripe-routing-line-regression.log`、`stripe-line-stale-dialog-{red,green}.log`、`stripe-routing-lint-verified.log`、`stripe-routing-chrome.log`、`stripe-routing-{pc,line}-year.png`。一次全量前端运行读到了参数化测试的中间编辑版本（预期写死年付、实际正确发月付），同一断言改为核对当前参数后定向运行通过。
- 后端全量：在同一隔离 PostgreSQL 环境运行 `pytest -q --tb=short --show-capture=no -p no:cacheprovider`，**2328 passed in 1272.56s（21 分 12 秒）**，退出码 0；见 `temp/stripe-routing-api-full.log`。
- 作者自审：价格检查留在服务端，新增行锁覆盖价格检查到建单/申请提交的窗口；订单回跳不新增绑定或开通操作；共享回跳只传 Session ID，支付历史与结果查询保留租户上下文。独立审查未执行。既有已登录会话在 LINE 结果请求期间收到 401 的自动恢复不在本次验证范围；已验证的是以访客身份打开结果并显式登录后继续同一地址。
- 本地复验阶段未使用真实凭据、未付款、未改 TEST 的待审申请，也未提交、推送、部署或归档。真实 Stripe、Webhook 和 LINE iOS/Android 仍待验收。

## 周期分流修复 TEST 交付（2026-12-10）

- 本轮经用户授权，将支付修复提交 `449a115c7c59748936bfec264fa2518ebafdb831` 推送 develop；[CI / TEST 48470558723](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/48470558723) 的 backend、frontend、contract、scripts、stack、test-deploy-gate 和 deploy-test / deploy 均成功。TEST 部署于 **2026-12-10T04:29:23Z** 完成。
- 发布后分别检查 PC、后台和 LINE 的 `/api/v1/health`：三站均 HTTP 200、`status=ok`、`database=ok`，且完整 SHA 与目标一致。PC 套餐页及返回页、后台支付订单页和 LINE 首页均返回 200 text/html；这只验证页面交付，不代表登录后或真实支付验收。
- 无关工作区改动未提交；未改动 TEST 原有待审申请、未付款、未发布生产或归档。由负责人验收真实 Stripe 回调及 LINE 真机支付。本节发布结果留在本地，不再另行推送触发部署。

## 本地取消增量验收（2026-12-10）

本节对应 Tasks 12–16 的未提交工作区，不以此前 TEST 交付证明本增量。负责人只授权本地实施、测试、文档和浏览器验证；未操作截图中的 TEST 订单，未直接改库重置、支付、提交、推送、部署或归档。凭据只在服务器环境变量文件与 GitHub Secrets 中；本次只使用固定本地测试占位值，所有临时产物位于根 `temp/`，`legacy/` 未修改，无关工作区改动保留。

### 命令与实际结果

- Python 在 `services/api/` 执行，保留 `tests/db_target_guard.py`；目标仅为 `127.0.0.1:55449 / saiflow_test_stripe`，集成测试顺序运行，不与另一套测试并发。前缀为 `NO_PROXY=localhost,127.0.0.1 TEST_DB_HOST=127.0.0.1 TEST_DB_PORT=55449 TEST_DB_NAME=saiflow_test_stripe TEST_DB_USER=postgres TEST_DB_PASSWORD=local-test-placeholder REQUIRE_INTEGRATION=1`。
- 实际执行器 `temp/stripe-cancellation-verify.py` 先运行全部 `tests/integration/test_payment*.py`、`test_billing*.py`、`test_migrations.py`，以及 `tests/unit/test_stripe_gateway.py`、`test_billing_time.py`，随后运行不带测试路径的项目完整 pytest。基础命令为 `.venv/Scripts/python.exe -m pytest -q --tb=short --show-capture=no -p no:cacheprovider`。
- 专项：**192 passed in 152.97s**，退出码 0，无跳过必需的集成测试；日志 `temp/stripe-cancellation-backend-focused.log`。完整后端：**2377 passed in 1103.07s (0:18:23)**，退出码 0，无失败或跳过；日志 `temp/stripe-cancellation-backend-full.log`。两组顺序运行，已读取完整结果。
- 仓库根 `pnpm test`：**1281/1281**（api-client 5、ui 210、LINE 459、admin 238、PC 369），退出码 0；`pnpm lint` 退出码 0。使用已缓存的 pnpm 入口 `temp/npm-cache/_npx/c56e1cdeeb5b5fb6/node_modules/pnpm/bin/pnpm.mjs` 及同目录 `.bin` PATH，不安装依赖。日志 `temp/stripe-cancellation-frontend-full.log`、`stripe-cancellation-frontend-lint.log`。
- 三应用分别执行 `pnpm --filter @saiflow/<app> exec tsc --noEmit -p tsconfig.json` 和 `exec vite build --outDir ../../temp/stripe-cancellation-build/<app>`，均退出 0；构建日志 `temp/stripe-cancellation-build.log`。
- `.venv/Scripts/python.exe -m ruff check app tests alembic` 及改动的 13 个 Python 文件格式检查退出 0：`All checks passed! / 13 files already formatted`。以现有 venv 直接执行，不额外同步依赖；日志 `temp/stripe-cancellation-ruff.log`。
- `pnpm generate:api-client` 与 api-client lint 通过，生成 `adminCancelPayment`、后台专属 DTO 和 cancelled 联合类型；接入专用 OpenAPI 没有新增后台接口，日志 `temp/stripe-cancellation-api-generation.log`。额外 Node 契约断言退出 0：客户 DTO 无 admin/关闭 ID，后台仅增加 admin，接入 API 无后台路径。最终文档和计划完成状态更新后，重新执行 OpenSpec strict 与 `git diff --check`，均退出 0。
- 不宣称无警告：前端测试仍有 jsdom 的伪元素 `getComputedStyle` 不支持、React act 与 Antd 框架警告；lint 仍有前述三个未改动的报表 Hook 警告；构建有 chunk 大小和 temp outDir 不自动清空提示。未扩大范围处理这些事项。

### TDD 与 AC 证据

`C/O/W/M/U/A/P/L` 分别表示 `test_payment_cancellation.py`、`test_payment_orders.py`、`test_payment_webhooks.py`、`test_migrations.py`、`test_stripe_gateway.py`、后台 `pages/payments.test.tsx`、PC `pages/payments.test.tsx`、LINE `features/billing/billing.test.tsx`。Stripe 网络返回为测试替身，HTTP 权限、数据库事务、锁与约束是真实应用和隔离 PostgreSQL。

| AC / 规则 | 本次测试证据 | 结果及边界 |
|---|---|---|
| 176-04、180-03 | O `test_cancelled_order_does_not_display_expired`；C `test_cancel_then_new_payment_has_new_reference`、`test_cancel_unavailable_and_tenant_visibility` | 25 小时仍 cancelled；手动新建 201/新引用，旧订单保留；跨租户 404，客户不见 admin/关闭 ID |
| 178 取消终态、179-05 | W `test_cancelled_unpaid_events_remain_terminal`、`test_cancelled_late_paid_is_manual`、`test_cancelled_multiple_paid_sessions_preserve_evidence`、`test_resolved_cancelled_payment_never_activates`、`test_cancelled_payment_refund_keeps_cancellation_reason` | 未付款通知不恢复等待；迟到付款/重新核对转人工，多个 Session 唯一保留；resolved 不重开，退款不擦掉取消来源，无新增订阅 |
| 181-03、182-04 | C `test_cancel_requires_admin_csrf_and_keys` | 客户/访客/owner 无后台会话被拒绝；CSRF 403，每项缺密钥 503，不能绕过依赖 |
| 181-04、034-04 | C `test_cancel_unpaid_confirming_preserves_subscription`、`test_cancel_then_new_payment_has_new_reference` | 个人 Kinder 月付；原订阅余 10 天及非空预占，订阅/免费额度/配额预占快照相同；一条取消审计，无取消导致的订阅变更 |
| 181-05 | C `test_cancel_rejects_unsafe_payment`、`test_cancel_rejects_local_terminal_order` | paid/no_payment_required、processing/succeeded/requires_capture、未知/未展开 Intent、已开通/已处理均拒绝，不强行关闭 |
| 181-06、181-08 | C `test_cancel_failure_preserves_closure_evidence`、`test_cancel_expiry_race_is_rechecked`、`test_cancel_checks_all_related_sessions` | 发现/重读/关闭/部分失败；本地绑定与列表并集，关闭后重读与再次发现；成功关闭证据可重试，失败不写 cancelled_at，不关闭共用链接 |
| 181-07、034-04 | C `test_cancel_is_idempotent` | 不同 admin 重试保留首次时间/admin，Stripe 不再关闭，成功取消审计一条 |
| 181-09 | C `test_cancel_without_checkout_session` | 查询成功空集合且无绑定可取消，无订阅、共用链接保持可用 |
| 181-10 | C `test_cancel_concurrent_webhook_and_recheck` | cancel-first 用 barrier 并发取消/通知/重查，无死锁；activation-first 先完成付款核对再取消，409 不覆盖。后一顺序不声称三请求同时竞速 |
| 181-11 | W `test_cancelled_unpaid_events_remain_terminal`；C `test_cancel_concurrent_webhook_and_recheck` | 迟到未付款/失败/过期通知与未付款重查保持 cancelled，不新增订阅 |
| 182-02/03 | U `test_expire_session_failure_is_sanitized`；C 不可用用例 | SDK InvalidRequest 固定 409，Stripe 异常固定 503，secret-sentinel 不外露；未读取实际凭据 |
| 187-04～06 | A 取消确认、防重复、已付款/终态禁用、409/503、关闭失败重试、筛选/元数据用例 | 确认前无 POST，只有 HTTP 成功提示并刷新，不伪造状态；原链接/核对/必填处理说明保留 |
| 184-02、185-07/08 | P 取消直达/轮询/历史、回套餐与再次确认、跨租户用例 | 停止等待且不触发激活缓存；导航无 POST，重新确认才新建，无申请收到或伪造到期日 |
| 053-08/09 | L 对称取消与新确认用例，auth 回归 | LINE 同一终态和新地址，切换租户不串缓存；登录/共享 Session 回跳原行为保留 |
| 迁移安全 | M `test_cancellation_migration_head_and_roundtrip`、`test_cancellation_migration_refuses_evidence_loss` 与旧迁移回归 | 0031 保留旧 pending/activated/订阅；取消或只有关闭证据时拒绝降级，不修改 0030 |

真实 RED→GREEN：模型 6 个预期失败后 20 通过；迟到付款 10 个失败后 webhook/orders/audit 46 通过；SDK 3 个缺 adapter 失败后 9 通过；取消接口新增路由 RED 后 API/SDK/通知/订单/审计 85 通过；后台 13 个缺控件失败后 18 通过；PC 5 个、LINE 4 个缺文案失败后分别 23 与 billing/auth 54 通过。日志使用 `temp/stripe-cancellation-{model,webhook,sdk,api,admin,pc,line}-{red,green}.log`；夹具、环境或浏览器脚本选择器错误不计功能 RED。

### 浏览器与作者审查

三端实际开发服务使用本地固定模拟 API，端口为 LINE 55273、PC 55274、admin 55275。内置浏览器导航超时且页面空白后，使用本机 Chrome/CDP；没有权限拒绝后的换通道操作。`node temp/stripe-cancellation-browser.cjs` 最终退出 0，**14 项矩阵通过**：后台确认取消/元数据、处理中拒绝、部分失败重试、核对与必填说明处理、取消筛选、配置链接入口；PC/LINE 各自确认中→取消、4200ms 不再轮询且 GET-only、返回套餐无 POST 后手动确认新 URL、跨租户 404、未设价年付申请。结果 `temp/stripe-cancellation-browser-results.json` 的 `errors: []`、`requests: []`，console 只有 Vite/React 开发信息，无 error/warning；截图 `stripe-cancellation-admin-cancelled.png`、`stripe-cancellation-pc-cancelled.png`、`stripe-cancellation-line-cancelled.png` 均在 temp，已目视核对。后台截屏等待关闭动画完成，表格保持原横向滚动，PC/LINE 取消说明与返回入口完整。多个早期脚本失败来自隐藏旧 Popconfirm、语言选择器/表格测量行、文案以及 LINE hash 路由保留工作空间的错误假设；依据实际 DOM/源代码修正测试脚本，未修改产品逻辑，不计功能 RED。LINE 使用本地浏览器模式验证新 URL 跳转；真实 LIFF `openWindow` 只由组件测试验证参数，不声称完成手机或 Stripe 验收。

作者单独审查了全部取消增量的权限/CSRF/双密钥、DTO 隔离、0031 证据保护、持久取消守卫、额外付款去重、行锁刷新、失败提交与三端只读回跳。取消只持有 order→audit，不调用 reconcile 或订阅服务；核对保留 SESSION→order→tenant→audit，逐 Session 提交。已确认开放会话关闭成功后才写 cancelled；部分关闭失败仅保存已确认 ID/失败审计，Stripe 与数据库非原子性不被隐藏。

独立审查代理一次调用返回 `Agent type 'general-purpose' is disabled via disallowedTools configuration`，未换代理类型或渠道重试。当前是作者自审，弱于独立审查，不能称作独立审查通过。

本轮裁决：使用根 temp JSON ledger 而非 `.superpowers` 临时目录，遵守临时隔离，成本是没有通用 skill workspace 格式；在已确认的 develop 工作区实施，不创建 worktree/分支、不 stash、不安装依赖，成本是改动仍与用户其他未提交内容同处一工作区；Ruff 使用已安装 venv 直接运行，覆盖相同模块，避免依赖同步。发布/归档步骤不在授权内，代码尚未交付 TEST，缺少真实 Stripe/LINE 设备和独立审查证据。

Deferred minor：页面级取消成功提示在后续另一行失败时仍保留，当前行的失败消息和状态正确，但提示可能产生歧义；不扩大本轮范围做提示重设计。前述已有框架/lint/build 警告保留。

### 后续真实验收（未执行）

另行授权发布后才可将 0031 和新取消接口交付 TEST；截图订单不猜 ID、不直接改库。真实账号、所有关联 Session/展开 Intent、共用链接仍可创建新付款、取消与实际付款竞态、签名通知及 LINE iOS/Android 回跳均待负责人验收。当前旧 TEST 订单没有被本轮本地实施取消。
