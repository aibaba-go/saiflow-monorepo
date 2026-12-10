---
doc_id: ADR-014
title: "Stripe 一次性在线支付"
type: adr
status: accepted
version: 1.1.0
updated: 2026-12-10
owner: Product Engineering
related: [FR-SYS-173, FR-SYS-177, FR-SYS-178, FR-SYS-182]
---

# ADR-014 — Stripe 一次性在线支付

## 背景

SaiFlow 保留线下申请与审批，新增按月或按年的一次性付款。平台需要逐档替换支付链接，且同一个测试链接可用于多个档位验证。用户已明确不需要自动续费、自动扣款或额外的 Stripe 运行模式配置。

## 决策

1. 使用 Stripe 托管 Payment Link，一项一次性价格、固定数量 1。按套餐与周期配置、替换或清除；正式链接要求 THB 与对应周期价格一致，测试链接允许跨档共用、金额与币种不同。测试属性以 Stripe 返回的 `livemode` 为准。
2. Web PC 与 LINE Mini 共用所选周期的价格分流：有价（含零价）只允许在线支付，未设价只允许线下申请；虽然可提前保存测试链接，但未设价周期不列支付选项、不创建订单。已提交的申请仍可审批。服务器只使用 `STRIPE_SECRET_KEY` 与 `STRIPE_WEBHOOK_SECRET`，仅 API 容器接收，使用 SecretStr，不回显或记录。缺任一项则拒绝在线写操作，已设价周期提示不可支付，不回退到线下；未设价的申请及已有申请审批不受影响。
3. 服务端 SDK 在当前 Stripe 账户分页查找 URL 精确匹配的链接，不请求用户提供的任意 URL，也不从 URL 猜链接 ID。订单保存链接、档位、周期、金额、币种与测试属性快照；随机引用不含个人信息，通过 `client_reference_id` 传给 Stripe。
4. Webhook 在 `/api/v1/payments/stripe/webhook` 接收原始请求体并验证签名，不依赖登录或 CSRF。先独立提交最小通知收据（事件 ID、类型、Session / PaymentIntent 标识），再重新读取 Stripe Session；不保存完整客户载荷、邮箱或卡信息。失败保留收据供重试，同事件 ID 去重。
5. 只在付款已到账且引用、链接、金额、币种、测试属性与一次性支付模式一致时开通。订单与租户锁保护关联，订单最多关联一段订阅；同档续费接在最后已排期的结束时间之后。不同 Session 的重复付款保留各自 Stripe 标识并转人工处理。
6. 两端共用 PC 域名下的 `/billing/return?session_id={CHECKOUT_SESSION_ID}`。有公用 LIFF ID 时，回跳页在 PC 登录前提供返回 LINE Mini 的入口，只传递编码后的 Checkout Session ID，不传凭据或租户。LINE Mini 登录保留完整结果地址；两端结果均只读，最多轮询 60 秒，不能激活或绑定付款；跨租户返回 404。后台重新核对使用与通知相同的快照规则。
7. 退款、争议、未知付款或核对不符转人工处理，不自动撤销订阅。管理员填写必填说明标记已处理；已处理记录不会被通知重试自动重新激活。有效期内只允许同档在线续费；待审批申请存在时不允许下单。
8. 迁移 0030 新建 PaymentLink、PaymentOrder、StripeEvent，并扩展订阅来源为 `online_payment`。已有在线支付订阅时拒绝降级，避免删除可追溯的付款与订阅关联。

## 影响

- 无需自建支付表单，不在 SaiFlow 处理卡号；真实支付与外部 Stripe 配置仍需单独授权验证。
- Payment Link 可被直接打开，或同一订单多次打开产生多个会话；不能以链接或浏览器跳转作为到账依据。
- 网络异常、延迟到账与通知丢失由持久收据、Stripe 重读与后台核对处理；人工处理不等于退款操作。
- 业务与管理员接口契约由 FastAPI OpenAPI 生成，需求正本见 `stripe-one-time-payment` 的 delta specs，验收证据仅存该 change。

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 1.1.0 | 2026-12-10 | Product Engineering | 双端按周期是否设价分流，付款回跳共用并提供 LINE Mini 结果入口 |
| 1.0.0 | 2026-12-10 | Product Engineering | 确认一次性链接、验签与持久收据、只读返回页、人工处理及凭据边界 |
