# 客户支付订单 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans in the main session. Steps use checkbox syntax for tracking.

**Goal:** 按已确认图片交付 PC/LINE「我的订单」、原单续付、客户安全取消、防重复建单和后台取消来源。

**Architecture:** 沿用支付订单快照、Stripe Payment Link 与现有核对/安全取消流程。客户 API 先验证当前租户权限，再获取 Stripe 网关；续付核对与 webhook 保持相同锁顺序，取消复用现有订单行锁。两端独立页面消费同一契约，列表保持只读，操作后刷新租户级缓存。

**Tech Stack:** FastAPI、SQLAlchemy/PostgreSQL、Alembic、React、React Query、Ant Design、LINE LIFF、Vitest。

**Spec:** 本目录 proposal.md 与 specs/{payments,web-pc,line-mini,web-admin}/spec.md。

## Global Constraints

- 付款期限为原建立时间加 24 小时；恰满 24 小时不得续付/首次客户取消。
- 客户只可处理待支付；管理员原有确认中安全取消范围不变。
- 不关闭共享链接、不改变取消订单的订阅/额度、不修改快照、不重建原订单。
- 用户授权、租户隔离、CSRF 在 Stripe 操作前执行；被动列表/结果查询不开通。
- 临时产物仅 temp/；不提交、不部署、不操作真实付款。
- 档位、周期、金额、语言与原登录/LINE 跳转行为不变。

## Review Focus

- 多会话中隐藏绑定会话已付款时不能返回付款地址（任务 2）。
- 原链接被配置替换后不能静默替换快照（任务 2）。
- 部分关闭失败与迟到付款保留客户来源而不自动开通（任务 1/2）。
- 切换租户/退出后迟到响应不能显示旧数据或跳转（任务 3/4）。
- 320px、中文/英文/泰文及权限不足不能丢操作边界（任务 4/6）。

### Task 1: 订单契约、取消来源与防重复（FR-SYS-176/180/197）

**Files:** services/api/app/{models/payment.py,schemas/payment.py,repositories/payment_repo.py,services/payment_order_service.py,services/payment_webhook_service.py}; services/api/alembic/versions/0034_customer_payment_orders.py; tests/integration/test_customer_payment_orders.py。

**Interfaces:** PaymentOrder 新增 cancelled_by_user_id；客户输出 payment_deadline/can_resume/can_cancel/cancellation_source，后台另含 cancelled_by_user_id。pending_order(db,tenant_id,code,period,now) 返回最新合格订单；创建冲突 payment_pending_exists，details.order_id。

- [x] 先写并运行重复建单、边界/并发、来源隐私与迟到证据测试。
- [x] 在现有租户事务锁内查询重复订单；添加迁移及来源序列化，保留旧管理员记录。
- [x] 运行原支付创建/取消/通知回归；适配旧测试中刻意重复建单的准备数据。

### Task 2: 客户支付操作（FR-SYS-194–196、197）

**Files:** services/api/app/services/customer_payment_service.py; routers/payments.py; schemas/payment.py; services/payment_webhook_service.py; tests/integration/test_customer_payment_orders.py。

**Interfaces:** POST /billing/payments/{order_id}/resume → PaymentResumedOut(order,payment_url?:str)；POST /{order_id}/cancel、/{order_id}/recheck → PaymentOrderOut。客户授权加载订单先于网关获取；复用取消服务，传 Actor("user",user_id)，管理员默认不变。

- [x] 写续付同单/快照、终态与期限、全部会话、安全取消、部分失败、权限/CSRF、显式刷新幂等测试并确认红灯。
- [x] 实现原地址生成，检查安全未付款会话；已付款/处理中按现有核对规则返回无地址。安全开放未付款不改为确认中；核对先会话锁再订单锁，返回地址前重新锁订单并检查期限/资格。
- [x] 取消保留首次操作者、客户状态限制、失败证据审计；迟到付款证据复制客户身份。
- [x] 运行 focused/full pytest、ruff；重新导出两个 OpenAPI 与 typed client。

### Task 3: PC 订单与提醒（FR-SYS-184/185/198/200）

**Files:** apps/web-pc/src/{billing/payments.ts,billing/PaymentHistory.tsx,billing/PayDialog.tsx,billing/PaymentReminder.tsx,pages/OrdersPage.tsx,pages/PlansPage.tsx,pages/PaymentReturnPage.tsx,layout/AppLayout.tsx,App.tsx,i18n/payments.*.ts,pages/payments.test.tsx}。

**Interfaces:** usePaymentOrders() 租户级只读查询；payments.resume/cancel/recheck；OrdersPage 五状态筛选、待支付突出、取消二次确认、加载/错误/空态；PaymentReminder 单笔详情/多笔计数。

- [x] 添加路由/状态操作、提醒、续付/取消/刷新及切租户迟到响应测试，运行红灯。
- [x] 实现独立 /orders、菜单与角标；套餐历史改为提醒/入口，确认购买前展示同档同周期原订单，409 引导查看原订单而非跳付款。
- [x] 结果页指向订单页；三语言文案；运行 PC 测试/类型检查。

### Task 4: LINE 订单与提醒（FR-SYS-053/199/200）

**Files:** apps/line-mini/src/{features/billing/payments.ts,features/billing/PaymentHistory.tsx,features/billing/OrdersPage.tsx,features/billing/PaymentReminder.tsx,features/billing/PlansPage.tsx,features/billing/PaymentReturnPage.tsx,pages/MyPage.tsx,App.tsx,i18n/en.ts,i18n/th.ts,i18n/zh.ts,features/billing/billing.test.tsx}。

- [x] 测试「我的」入口/待支付计数、五筛选、确认取消、同单续付 LIFF 外部窗口、切租户中止与错误。
- [x] 实现 /orders 卡片、待支付优先；不加底栏；迁移历史、付款结果入口、提示及三语言。
- [x] 运行 LINE 测试/类型检查。

### Task 5: 后台来源与文档（FR-SYS-187/197）

**Files:** apps/web-admin/src/{pages/PaymentOrdersPage.tsx,i18n/payments.*.ts,pages/payments.test.tsx}; docs/10-product/Glossary.md; docs/30-design/Data-Model.md；生成的 API-Spec.md/openapi*.json 与 packages/api-client/src/generated/schema.ts。

- [x] 写客户取消显示来源/用户身份、旧管理员来源、迟到付款保留来源测试并运行红灯。
- [x] 实现来源显示，不改变管理员重查/取消/人工处理；同步实体和术语，API 通过生成更新。
- [x] 运行后台及客户端契约回归。

### Task 6: 全量验证与浏览器（全部 AC）

- [x] 在专用本地测试数据库运行全量 pytest；运行 workspace test/lint/build。
- [ ] 启动本地三端开发服务；浏览器验证订单发现、同单继续、安全取消、状态/筛选、提醒/计数和错误/空态。主要路径已检查，LINE 故障态受隐藏窗口影响，仅组件测试覆盖，详见 verification.md。
- [ ] 验证 LINE 320/390px 与三语言；检查控制台、网络和套餐/结果页回归。三语 iframe 几何与主要回归已检查，可见手机视觉及截图未覆盖。
- [x] 将实际命令/结果、AC 映射、真实 Stripe/LIFF 未覆盖边界写 verification.md；自审 diff，保留主目录其他修改。

## 检查点

用户已确认图片设计并明确要求开始实施；主会话依此执行，不重复设计确认。新增业务取舍超出规格时才暂停。归档依赖 stripe-one-time-payment 先归档，本次不擅自归档其他 change，不提交或部署。
