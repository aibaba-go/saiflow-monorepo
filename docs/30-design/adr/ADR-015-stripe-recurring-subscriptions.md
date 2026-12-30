---
doc_id: ADR-015
title: "Stripe 自动续费与客户门户"
type: adr
status: accepted
version: 1.0.0
updated: 2026-12-24
owner: Product Engineering
---

# ADR-015 — Stripe 自动续费与客户门户

## 背景

新在线购买按月或按年自动扣款。用户通过 Stripe 客户门户取消未来续费，仍保留已付款周期和历史权益。本决策替代 ADR-014 的新建一次性付款部分；历史一次性订单的查询、安全取消与迟到付款核对仍保留，不自动转为扣款授权。

行为契约见 `stripe-recurring-subscriptions` 变更的 payments、billing、web-pc、line-mini、web-admin delta specs（FR-SYS-201～210）。

## 决策

- 管理员继续按套餐 × 月／年配置 Payment Link，服务器从中验证唯一 active recurring Price、固定数量 1、不可调数量及 interval count 1。正式金额／THB 币种匹配目录；测试金额和币种可不同，周期不可不同。
- 服务器使用 Stripe SDK 15.6.2、API `2026-08-26.dahlia` 创建 `mode=subscription` Checkout。Customer 按租户与 livemode 绑定，不按邮箱或同一用户跨租户共用。
- 创建前提交 Customer 意图、订单不可变快照、唯一阻断关系和稳定幂等键，再调用 Stripe。网络调用不持有数据库锁。未知结果只恢复原对象；首次请求超过 24 小时不重放创建键，不凭本地期限或单次空查询认定外部安全结束。
- 分离外部自动续费关系、账单、已付截止时间和本地权益。完整分页重读账单服务行与付款证据；非零账单须有成功的真实付款证据，合法零价账单不虚构 PaymentIntent。仅核对成功的已付账单实际 S/E 发放一段本地权益，每账单至多一次。
- 首次立即起算，不折算、退款或追加旧剩余天数；保留旧权益及重叠。续费失败无额外宽限期，实际可用时间仍由本地连续覆盖计算；自然月用量与免费额度规则不变。
- 同租户最多一项未安全终止的在线关系。欠费、未知、处理中、预约取消及未解决的重复关系阻止再次购买；异常付款保留证据并转人工，不自动退款或撤销权益。
- 统一锁顺序为 tenant advisory lock → recurring/customer/order → entitlement/audit。验签通知先持久化最小事件收据；处理失败保留并允许重试。返回页或订阅 active 状态不发权益。
- 客户门户必须为当前账户 active 默认配置：启用账单与支付方式管理；取消为 `at_period_end`，proration 为 `none`；禁用套餐变更。服务器只读校验配置，不替管理员修改 Stripe。
- 仅个人本人、组织 owner 或持有 PLAN_APPLY 权限的已登录用户可创建门户。授权与 CSRF 在外部调用前校验；客户端不得提供 Customer、Subscription、Price、配置或回跳 URL。门户地址即时返回并 `no-store`，不持久化、审计或记录。
- 回跳只使用服务端 `web_pc_origin` 固定路径。门户返回标记触发显式授权 POST 同步，不能假定已取消；普通 GET 不核对付款或修改权益。客户端对迟到响应再次核对身份、租户和权限。
- 仅关联 StripeInvoice 的本地权益禁止后台编辑到期日；历史一次性与其他来源仍沿用原规则。

## 后果与运维边界

数据库迁移 0035 增加 StripeCustomer、RecurringSubscription、StripeInvoice 以及原订单的持久 Checkout 状态；旧订单保留 `one_time`。存在自动续费证据时拒绝降级，回滚须兼容数据库且不能恢复旧新建一次性付款路径。部署前必须验证账户默认门户和通知事件，真实 Stripe 配置、付款及部署需另行授权。

## Version History

| Version | Date | Author | Change |
|---|---|---|---|
| 1.0.0 | 2026-12-24 | Product Engineering | 自动续费、精确已付周期、客户门户与历史付款边界 |
