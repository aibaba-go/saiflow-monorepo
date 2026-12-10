# Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-053 套餐、用量与续费申请
首页的用量卡片与"套餐"页 SHALL 按当前租户显示：档位、有效期（或没有订阅、已到期）、本月扫描配额、已用与剩余次数、免费额度余量（组织另显示到期时间，个人租户到期期间显示"暂停"）。

"套餐"页 SHALL 显示四档套餐的每月扫描次数、成员人数上限与价格（按月价与按年价，泰铢；没有设定价格的显示"联系我们"），标出当前档位；按 PRD §4.9 的档位规则提供开通、续费入口（个人租户只有 Kinder；组织最低 Starter；有效期内不能降档）。所选周期的分流、确认、申请成功提示与防重复提交 SHALL 同 FR-SYS-183。已有待处理的申请时 SHALL 在页面顶部显示处理中的申请（目标档位与提交时间），不发起新的申请或支付。游客 SHALL 只看到线下联系的说明，不能提交。没有"套餐申请"权限的成员 SHALL 只能查看。

LINE Mini SHALL 提供同 FR-SYS-184 的租户支付记录，并支持从共同的 Stripe 回跳页打开 LINE Mini 查看同笔订单。付款结果、等待及开通规则 SHALL 同 FR-SYS-185；如需登录，使用 LINE Mini 登录并返回同笔订单，而非要求登录 PC。收到平台 admin 取消订单的结果后 SHALL 显示"已取消"、退出付款等待并提供"返回套餐"入口，可按当前资格重新发起；SHALL NOT 自动支付、自动申请或修改订阅与用量。新增文案 SHALL 使用 en、th、zh。

#### Scenario: AC-FR-SYS-053-01 查看用量
- **GIVEN** 当前租户为组织 O，订阅有效的 Starter，本月已用 120，免费额度 40
- **WHEN** 用户查看首页
- **THEN** 用量卡片显示 Starter、有效期、5,000 中剩余 4,880、免费额度 40 及其到期时间

#### Scenario: AC-FR-SYS-053-05 显示价格
- **GIVEN** 套餐目录中 Kinder 年付 888、Starter 月付 599 与年付 5,990，Intermediate 与 Advance 没有设定价格
- **WHEN** 用户打开"套餐"页
- **THEN** Kinder 显示"888 / 年"，Starter 显示"599 / 月"与"5,990 / 年"，Intermediate 与 Advance 显示"联系我们"

#### Scenario: AC-FR-SYS-053-02 提交续费申请
- **GIVEN** owner 打开"套餐"页，没有待处理的申请，Intermediate 按月未设价
- **WHEN** 选择 Intermediate、按月，在确认框中确认
- **THEN** 提示"申请已收到，我们会尽快联系您"；页面顶部显示处理中的 Intermediate 申请与提交时间，其他"申请"按钮不可用

#### Scenario: AC-FR-SYS-053-03 档位规则
- **GIVEN** 组织 O 的 Intermediate 订阅仍在有效期内
- **WHEN** owner 打开"套餐"页
- **THEN** Starter 与 Kinder 不显示开通入口；Intermediate 显示"续费"，Advance 提供开通入口，已设价的 Advance 周期不能购买或申请

#### Scenario: AC-FR-SYS-053-04 游客与无权限成员
- **GIVEN** 游客，或没有"套餐申请"权限的成员
- **WHEN** 打开"套餐"页
- **THEN** 游客看到线下联系的说明；成员看到档位与用量但没有开通、续费或支付入口

#### Scenario: AC-FR-SYS-053-06 线上支付与回到小程序
- **GIVEN** Kinder 年付有价格和链接，月付未设价，没有待审批申请
- **WHEN** 客户选择年付并确认，再从 Stripe 回跳页选择返回 LINE Mini
- **THEN** 年付只建立支付订单；客户可在 LINE Mini 查看同笔结果和租户支付记录；未支付或未确认时结果页不开通订阅

#### Scenario: AC-FR-SYS-053-07 已设价但不可支付
- **GIVEN** 所选周期已设价但在线支付不可用
- **WHEN** 客户选择该周期
- **THEN** 提示不可用，未提交申请也不显示申请成功提示

#### Scenario: AC-FR-SYS-053-08 取消后退出等待并重试
- **GIVEN** 本人在 LINE Mini 查看一份确认中的 Kinder 订单，平台 admin 按 FR-SYS-181 成功取消，Kinder 同周期仍可在线支付
- **WHEN** 结果页刷新得到已取消，本人选择"返回套餐"并重新确认支付
- **THEN** 结果页显示"已取消"且停止等待与轮询，保留的支付记录也显示"已取消"；只有重新确认才建立新订单并打开其付款地址，不复用旧引用、不提交申请、不显示申请已收到，原订阅、到期日、配额与已用次数均不因取消改变

#### Scenario: AC-FR-SYS-053-09 其他租户的取消结果不可见
- **GIVEN** 当前租户为组织 P，付款会话对应组织 O 的已取消订单
- **WHEN** 客户在 LINE Mini 查询该结果
- **THEN** 显示未找到，不展示 O 的订单或取消信息，也不改变任一租户的订阅或用量
