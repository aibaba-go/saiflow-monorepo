# Stripe 一次性在线支付

## Why

今天续费与开通只能提交申请、线下收款后由平台 admin 开通（[PRD §4.9](../../../docs/10-product/PRD-SaiFlow.md#49-账户租户与计费模块)、FR-SYS-030、FR-SYS-032），客户要等人工处理才能继续识别。负责人于 2026-12-10 决定接入 Stripe，让客户自助按月或按年一次性付款，付款后立即开通。在线支付原列在 [Vision-Scope](../../../docs/10-product/Vision-Scope.md) 的范围外（未排期），本变更由负责人提出，将其纳入范围。

## What Changes

- 平台 admin 可以为每个档位的按月和按年分别配置一个 Stripe Payment Link，随时替换或停用。系统保存时向 Stripe 核对该链接：一次性付款、可用、只含一个商品。正式链接的金额与币种须与套餐价格一致；测试链接不要求一致，因此同一个测试链接可用于全部档位。
- PC 与 LINE Mini 套餐页统一按所选周期分流：有价格且可支付时确认实付金额后跳转 Stripe；未设价时提交平台 admin 审批；有价格但支付不可用时不回退到审批。两端均提供支付记录；Stripe 继续使用同一个回跳地址，客户也可以从回跳页打开 LINE Mini 查看结果。
- 系统只在收到并验证 Stripe 的签名通知、并向 Stripe 核对付款状态、金额与订单后才开通订阅。开通与续费沿用现有档位规则（同档顺延），新增订阅来源"在线支付"。重复通知不会重复开通。
- 付款成功但无法开通（如档位规则已不允许、金额不符），以及退款与争议，都标为待人工处理。平台 admin 可以在后台查看支付订单、向 Stripe 重新核对，并在处理后关闭。
- 后端仅受理未设价周期的新线下申请；已有申请和后台审批处理不变。FR-SYS-030 中"付款一律线下进行，系统 SHALL NOT 按价格收费"改为允许在线支付。
- 运行配置只新增服务端的 Stripe 密钥与通知签名密钥两项。不设单独的运行模式配置，测试与正式按 Stripe 返回的链接属性区分。

## Capabilities

### New Capabilities

- `payments`（FR-SYS-173～182）：在线支付的后端规则，包括支付链接配置与核对、可用性、支付订单、Stripe 签名通知、开通订阅、待人工处理、查看与后台处理，以及配置与安全。

### Modified Capabilities

- `billing`：FR-SYS-030 允许在线支付；FR-SYS-012 增加订阅来源"在线支付"；FR-SYS-032 限定未设价的周期可申请；FR-SYS-034 增加在线支付相关的操作日志。
- `web-pc`（新增 FR-SYS-183～185）：按所选周期分流、支付记录与支付结果页。保留 FR-SYS-102 的套餐展示和审批交互，由 FR-SYS-183 限定申请适用周期。
- `line-mini`：FR-SYS-053 的开通、续费与申请遵循相同分流规则，并提供支付记录和结果页。
- `web-admin`（新增 FR-SYS-186～187）：支付链接配置与支付订单处理页面。

## Impact

- **后端（services/api）**
  - 新增支付链接配置、支付订单与 Stripe 通知记录的数据与迁移。
  - 新增客户、后台与 Stripe 通知接口。通知接口不要求登录与 CSRF，只接受有效签名。
  - 订阅开通复用 `subscription_service`，需支持系统作为操作者。
  - 新增 Stripe SDK 依赖。
- **前端**
  - apps/web-pc、apps/line-mini：套餐页、支付记录与支付结果页。
  - apps/web-admin：套餐页的支付链接配置，以及新的支付订单页。
  - 新增文案均需提供 en、th、zh；web-admin 只需 zh、en。
- **部署**
  - `scripts/deploy/env.example` 与 `compose.yaml` 新增 `STRIPE_SECRET_KEY`、`STRIPE_WEBHOOK_SECRET`，只传给 API 服务。
  - 负责人已在 Stripe 中配置通知地址 `https://<APP_HOST>/api/v1/payments/stripe/webhook`，以及付款后跳转地址 `https://<APP_HOST>/billing/return?session_id={CHECKOUT_SESSION_ID}`。实现须使用这两个路径。
- **文档**
  - 实现时同步更新 PRD §4.9、Vision-Scope、Glossary（新增"在线支付订单"等术语）、Data-Model、API-Spec、部署说明（docs/deployment/README.md）与用户手册。
  - 另需新增一份 ADR，说明 Stripe 凭据边界及为何以通知为准开通。
- **安全**
  - 密钥只存在服务器环境变量文件与 GitHub Secrets 中，不回显、不记录，前端不接触。
  - 付款跳转中的订单引用为随机值，不含租户、用户或个人信息（PDPA、NFR-SEC-*）。

## 需负责人确认的默认决定

1. **退款与争议：** 系统只标记为待人工处理，不自动撤销已开通的订阅，由平台 admin 决定是否调整。
2. **有效期内跨档升级：** 不支持在线支付；只有未设价的周期可提交申请。不改变后台设定订阅的权限。
3. **已有待审批申请：** 此时不显示"在线支付"，避免同一需求既付款又被线下处理。

## Non-goals

- 自动续费、订阅制扣款与保存支付方式。
- 在系统内发起退款、按剩余天数折算的升级，以及优惠码由系统计价。
- 泰国税务发票与收据的生成；Stripe 自带的收据不在系统控制范围内。
- 改动免费额度、配额计量与线下申请审批流程。
