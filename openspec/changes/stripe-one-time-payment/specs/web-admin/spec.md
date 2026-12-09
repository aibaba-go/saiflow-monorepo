# Spec Delta

## ADDED Requirements

### Requirement: FR-SYS-186 支付链接配置页面
admin 的套餐目录页 SHALL 为每档显示按月与按年的支付链接状态：
- 未配置；或
- 已配置，并显示链接、Stripe 金额与币种、测试或正式。

页面 SHALL 显示 Stripe 是否已配置（只显示"已配置"或"未配置"，FR-SYS-182）。

**编辑：** admin SHALL 可以填写、替换或清除某档某周期的支付链接，保存前 SHALL 确认。规则见 FR-SYS-173 与 FR-SYS-174：
- 核对未通过时，SHALL 在链接输入框下显示原因，例如"不是一次性付款链接""金额与套餐价格不一致""链接不存在或已停用"，配置不变；
- 保存成功但付款后不会回到支付结果页时，SHALL 显示该提示；
- Stripe 未配置时，SHALL 说明需先在服务器配置 Stripe 凭据，编辑不可用。

新增文字 SHALL 使用 zh、en 资源。

#### Scenario: AC-FR-SYS-186-01 配置测试链接
- **GIVEN** Stripe 已配置，Starter 按月未配置链接
- **WHEN** admin 编辑 Starter 按月，填写一个可用的测试链接，确认后保存
- **THEN** Starter 按月显示该链接、其金额与币种，并标为测试

#### Scenario: AC-FR-SYS-186-02 核对未通过
- **GIVEN** 一个订阅制的 Stripe 链接
- **WHEN** admin 把它填为 Starter 按月的链接并保存
- **THEN** 链接输入框下显示"不是一次性付款链接"，Starter 按月的配置不变

#### Scenario: AC-FR-SYS-186-03 Stripe 未配置
- **GIVEN** 服务器没有配置 Stripe 凭据
- **WHEN** admin 打开套餐目录页
- **THEN** 显示 Stripe 未配置及需先配置的说明，支付链接不可编辑；其他套餐字段仍可修改

### Requirement: FR-SYS-187 支付订单与人工处理页面
admin 后台 SHALL 有"支付订单"页，可以按状态筛选，按建立时间倒序列出在线支付订单与没有租户的付款（FR-SYS-181），每条包括：
- 租户、发起人、档位、周期；
- 金额与币种、测试或正式；
- 状态、待人工处理的原因；
- 建立与付款时间，以及 Stripe 付款会话与付款标识。

**操作：**
- 从一条记录 SHALL 可以进入该租户的订阅与预占（FR-SYS-066）。在线支付开通的那段订阅，来源显示为"在线支付"。
- admin SHALL 可以对一条记录"重新核对"，完成后刷新该条的状态。
- admin SHALL 可以对"待人工处理"的记录"标记已处理"：先填写处理说明（必填）并确认。

新增文字 SHALL 使用 zh、en 资源。

#### Scenario: AC-FR-SYS-187-01 查看待人工处理
- **GIVEN** 有一笔金额不符的待人工处理付款，以及一份已开通的订单
- **WHEN** admin 在"支付订单"页选择状态"待人工处理"
- **THEN** 只显示前者，含租户、档位、金额、原因"金额不符"与 Stripe 付款标识

#### Scenario: AC-FR-SYS-187-02 重新核对
- **GIVEN** 一份在 Stripe 中已付款、系统中仍为"待支付"的订单
- **WHEN** admin 点"重新核对"
- **THEN** 该条变为"已开通"；进入该租户的订阅与预占，看到一段来源为"在线支付"的订阅

#### Scenario: AC-FR-SYS-187-03 标记已处理
- **GIVEN** 一笔待人工处理的付款
- **WHEN** admin 点"标记已处理"，不填说明时尝试确认，随后填写"已在 Stripe 全额退款"并确认
- **THEN** 不填时提示说明必填，状态不变；填写后状态为"已处理"并显示该说明
