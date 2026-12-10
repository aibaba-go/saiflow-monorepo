# Spec Delta

## ADDED Requirements

### Requirement: FR-SYS-173 支付链接配置
平台 admin SHALL 可以为每个档位的按月与按年分别配置一个 Stripe 支付链接（Payment Link），也可以替换或清除；同一个链接 MAY 配置给多个档位与周期。只接受后台会话。

保存时，系统 SHALL 用服务端的 Stripe 密钥向 Stripe 读取该链接，并核对以下各项。任一项不满足时 SHALL 返回 HTTP 400 并指出链接字段，配置不变：
- 链接属于该密钥对应的 Stripe 账户，且处于可用状态；
- 为一次性付款，不是订阅；
- 只含一个商品，数量固定为 1。

链接付款后的跳转地址不是本环境的支付结果页时，系统 SHALL 仍然保存，并提示付款后客户不会回到支付结果页。清除链接后，该档位该周期 SHALL 不能在线支付。

#### Scenario: AC-FR-SYS-173-01 不可用的链接
- **GIVEN** 一个订阅制链接、一个已停用的链接，以及一个 Stripe 中不存在的链接
- **WHEN** 平台 admin 分别把它们配置给 Starter 按月
- **THEN** 都返回 HTTP 400 并指出链接字段，配置不变

#### Scenario: AC-FR-SYS-173-02 替换与清除
- **GIVEN** Starter 按月已配置链接 A
- **WHEN** 平台 admin 替换为可用的链接 B，随后清除
- **THEN** 替换后新订单使用链接 B；清除后 Starter 按月不能在线支付

#### Scenario: AC-FR-SYS-173-03 跳转地址提示
- **GIVEN** 一个可用的测试链接，付款后跳转到 Stripe 默认的完成页
- **WHEN** 平台 admin 把它配置给 Kinder 按年
- **THEN** 保存成功，并提示付款后客户不会回到支付结果页

#### Scenario: AC-FR-SYS-173-04 只接受后台会话
- **GIVEN** 一个有效的客户会话
- **WHEN** 调用配置支付链接的后台接口
- **THEN** 被拒绝（HTTP 401 或 403），配置不变

### Requirement: FR-SYS-174 测试链接与正式链接
保存支付链接时，系统 SHALL 记录链接的金额与币种，以及链接属于 Stripe 测试环境（测试链接）还是正式环境（正式链接）。

- **正式链接：** 币种 SHALL 为泰铢，金额 SHALL 等于该档位该周期的套餐价格（FR-SYS-030）。不一致或价格未设定时，SHALL 返回 HTTP 400 并指出链接字段，配置不变。
- **测试链接：** SHALL 不要求金额与币种和套餐价格一致，以便同一个测试链接用于全部档位验证。

#### Scenario: AC-FR-SYS-174-01 一个测试链接用于全部档位
- **GIVEN** 一个可用的一次性测试链接，金额为 20 美元
- **WHEN** 平台 admin 把它配置给 Kinder 按年、Starter 按月与 Starter 按年
- **THEN** 三项都保存成功，都标为测试链接，金额显示为 20 美元

#### Scenario: AC-FR-SYS-174-02 正式链接的金额须与价格一致
- **GIVEN** 一个可用的一次性正式链接，金额为 599 泰铢；Starter 按月价为 599，按年价为 5,990
- **WHEN** 平台 admin 把它配置给 Starter 按月，以及 Starter 按年
- **THEN** 前者保存成功；后者返回 HTTP 400 并指出链接字段，Starter 按年的配置不变

### Requirement: FR-SYS-175 在线支付的可用性
以下人员 SHALL 可以为当前租户在线支付，人员范围与 FR-SYS-032 相同：
- 个人租户：本人；
- 组织：owner 与持有"套餐申请"权限点的成员。

游客 SHALL NOT 在线支付。

一个档位的一个周期 SHALL 只在以下条件同时满足时可以在线支付：
- 所选周期已设价（包括零价），且已配置符合 FR-SYS-173、FR-SYS-174 的 Stripe 支付链接；测试链接可以预先保存，但未设价周期不能用它发起支付；
- 档位适用于该租户（FR-SYS-012）；
- 租户有有效订阅时，档位与当前档位相同（同档续费）。有效期内的跨档升级 SHALL NOT 在线支付；按 FR-SYS-032，仅未设价的周期可提交申请；
- 租户没有待审批的申请（FR-SYS-032）。

客户查看套餐目录或用量时，系统 SHALL 告知当前租户哪些档位与周期可以在线支付，以及各自的应付金额、币种与是否为测试链接。

#### Scenario: AC-FR-SYS-175-01 同档续费可以，有效期内跨档不行
- **GIVEN** 组织 O 的 Starter 订阅有效，Starter 与 Intermediate 的按月都已设价且配置了链接，Intermediate 按年未设价
- **WHEN** owner 查看可在线支付的档位，并为 Intermediate 按月发起在线支付
- **THEN** 只有 Starter 可以在线支付；为 Intermediate 发起时返回 HTTP 409 与 `payment_unavailable`，不建立订单；Intermediate 仅按年可提交申请

#### Scenario: AC-FR-SYS-175-04 未设价周期的测试链接
- **GIVEN** Kinder 月付未设价，平台 admin 已保存月付测试链接
- **WHEN** 本人查看套餐目录并直接请求建立 Kinder 月付订单
- **THEN** 月付不在可支付选项中；请求返回 HTTP 409 与 `payment_unavailable`，不建立订单

#### Scenario: AC-FR-SYS-175-02 已有待审批申请
- **GIVEN** 组织 O 没有订阅，有一条待审批的申请，Starter 按月已配置链接
- **WHEN** owner 为 Starter 按月发起在线支付
- **THEN** 返回 HTTP 409 与 `payment_unavailable`，不建立订单

#### Scenario: AC-FR-SYS-175-03 没有权限
- **GIVEN** 组织 O 中一名角色不含"套餐申请"的成员，以及一个游客
- **WHEN** 分别发起在线支付
- **THEN** 前者返回 HTTP 403，游客返回 HTTP 401，都不建立订单

### Requirement: FR-SYS-176 建立支付订单
客户发起在线支付时，系统 SHALL 重新检查 FR-SYS-175 的条件，并向 Stripe 重新读取链接：链接 SHALL 仍可用；正式链接的金额 SHALL 仍等于当前价格。

全部通过后，系统 SHALL 建立一份状态为"待支付"的在线支付订单，记录：
- 租户、发起人、档位、周期；
- 应付金额与币种、是否为测试链接，以及所用的链接。

系统 SHALL 为订单生成随机的订单引用，不含租户、用户或其他个人信息，并返回带有该引用的 Stripe 付款地址。

拒绝的情形：
- 不满足条件时，SHALL 返回 HTTP 409 与错误码 `payment_unavailable`，不建立订单；
- 档位不适用于该租户时，SHALL 返回 HTTP 400 并指出档位字段。

创建后 24 小时仍未付款的订单 SHALL 显示为"已过期"；之后仍收到该订单的付款时，按 FR-SYS-178 处理。同一租户 MAY 同时有多份待支付的订单。

#### Scenario: AC-FR-SYS-176-01 没有订阅的组织发起支付
- **GIVEN** 组织 O 没有订阅，Starter 按月已配置链接，O 的 owner 已登录
- **WHEN** owner 为 Starter 按月发起在线支付
- **THEN** 建立一份待支付的订单，记录 Starter、按月、链接的金额与币种；返回的付款地址带有订单引用，引用中不含 O 的标识或 owner 的信息

#### Scenario: AC-FR-SYS-176-02 价格改后正式链接不再可用
- **GIVEN** Starter 按月配置了 599 泰铢的正式链接，随后平台 admin 把 Starter 按月价改为 650
- **WHEN** owner 为 Starter 按月发起在线支付
- **THEN** 返回 HTTP 409 与 `payment_unavailable`，不建立订单

#### Scenario: AC-FR-SYS-176-03 未付款的订单过期
- **GIVEN** 一份 25 小时前建立、尚未付款的订单
- **WHEN** 发起人查看支付记录
- **THEN** 该订单显示为"已过期"

### Requirement: FR-SYS-177 支付通知的验证与去重
系统 SHALL 接收 Stripe 的支付通知，并用服务端的通知签名密钥验证每条通知的签名。签名缺失或无效时，SHALL 返回 HTTP 400，不改变任何订单与订阅。该接口 SHALL NOT 要求登录会话。

系统 SHALL 在答复 Stripe 收到之前持久记录通知：
- 同一条通知（Stripe 通知标识相同）SHALL 只处理一次；重复送达时 SHALL 答复收到，不改变任何数据；
- 处理失败的通知 SHALL 保留，可以重试，不丢失；
- 与支付无关的通知类型 SHALL 答复收到并忽略。

#### Scenario: AC-FR-SYS-177-01 重复通知只开通一次
- **GIVEN** 一份订单的付款完成通知已处理，订单已开通
- **WHEN** Stripe 再次送达同一条通知，以及送达同一付款会话的延迟付款成功通知
- **THEN** 系统答复收到；订阅记录只有一段，订单仍为"已开通"

#### Scenario: AC-FR-SYS-177-02 签名无效
- **GIVEN** 一份待支付的订单
- **WHEN** 系统收到一条声称该订单已付款、但签名缺失或无效的通知
- **THEN** 返回 HTTP 400；订单仍为"待支付"，没有新的订阅

#### Scenario: AC-FR-SYS-177-03 处理失败后重试
- **GIVEN** 一条签名有效的付款完成通知已被记录，处理时因数据库暂时不可用而失败
- **WHEN** 之后重试处理该通知
- **THEN** 订单开通一次，订阅记录只有一段

### Requirement: FR-SYS-178 核对付款与开通订阅
收到付款完成或延迟付款成功的通知时，系统 SHALL 向 Stripe 读取对应的付款会话，SHALL NOT 只依据通知内容。只有以下各项全部相符，才开通订阅：
- 付款状态为已付款；
- 订单引用对应一份在线支付订单；
- 所用链接、金额、币种与测试或正式属性与订单记录一致。

系统 SHALL 按 FR-SYS-012 为订单的租户开通订单的档位与周期：来源为"在线支付"，操作者为系统，开始与结束时间按默认规则计算。开通后订单 SHALL 变为"已开通"并关联该段订阅；同一订单 SHALL 最多开通一次。

其他结果：
- 付款已提交但尚未到账（延迟付款）时，订单 SHALL 为"确认中"，不开通；
- 延迟付款失败时，订单 SHALL 为"支付失败"；
- 付款会话过期时，尚未付款的订单 SHALL 为"已过期"；
- 已开通的订单 SHALL NOT 因之后到达的失败或过期通知而改变。

#### Scenario: AC-FR-SYS-178-01 付款成功即开通
- **GIVEN** 没有订阅的组织 O 有一份 Starter 按月的待支付订单
- **WHEN** O 付款完成，系统收到签名有效的付款完成通知，核对一致
- **THEN** O 有有效的 Starter 订阅，自开通时起一个月，来源为"在线支付"；订单变为"已开通"

#### Scenario: AC-FR-SYS-178-02 同档续费顺延
- **GIVEN** 组织 O 的 Starter 订阅还剩 10 天，O 为 Starter 按月付款完成
- **WHEN** 系统处理付款完成通知
- **THEN** O 新增一段 Starter，从原结束时间起一个月；剩余 10 天不丢失

#### Scenario: AC-FR-SYS-178-03 延迟到账
- **GIVEN** 一份待支付的订单，客户使用延迟到账的付款方式
- **WHEN** 系统先收到付款已提交、尚未到账的通知，随后收到延迟付款成功的通知
- **THEN** 第一次后订单为"确认中"，没有订阅；第二次后订单为"已开通"

#### Scenario: AC-FR-SYS-178-04 迟到的过期通知
- **GIVEN** 一份已开通的订单
- **WHEN** 系统收到同一付款会话的过期通知
- **THEN** 订单仍为"已开通"，订阅不变

### Requirement: FR-SYS-179 待人工处理的付款
以下情形 SHALL 把付款记为"待人工处理"并记录原因，SHALL NOT 开通或改变订阅：
- 已付款，但核对不一致；
- 已付款，但开通时已不符合档位规则，例如期间已被设定为更高档位；
- 已付款，但找不到对应的订单，例如直接打开链接付款、没有订单引用。这时记为一笔没有租户的付款；
- 已开通的订单之后发生退款（全额或部分）或争议。订阅保持不变。

#### Scenario: AC-FR-SYS-179-01 金额不符
- **GIVEN** 一份记录为 599 泰铢的订单
- **WHEN** Stripe 中对应付款会话的实付金额为 1 泰铢
- **THEN** 付款记为"待人工处理"，原因指出金额不符；没有新的订阅

#### Scenario: AC-FR-SYS-179-02 开通时档位规则已不允许
- **GIVEN** 组织 O 有一份 Starter 按月的订单；付款前，平台 admin 为 O 设定了有效的 Intermediate
- **WHEN** O 付款完成，系统处理通知
- **THEN** 付款记为"待人工处理"，原因指出档位规则；O 的订阅仍为 Intermediate

#### Scenario: AC-FR-SYS-179-03 没有订单引用的付款
- **GIVEN** 有人直接打开已配置的链接付款，付款地址不带订单引用
- **WHEN** 系统处理付款完成通知
- **THEN** 记为一笔没有租户的"待人工处理"付款，含金额与 Stripe 付款标识；任何租户的订阅都不变

#### Scenario: AC-FR-SYS-179-04 退款
- **GIVEN** 一份已开通的订单
- **WHEN** 该付款在 Stripe 中被全额退款，系统收到退款通知
- **THEN** 订单记为"待人工处理"，原因指出退款；订阅不变

### Requirement: FR-SYS-180 客户查看支付订单
可以为租户在线支付的人员（FR-SYS-175）SHALL 可以查看本租户的在线支付订单，每份包括：
- 建立时间、档位、周期；
- 应付金额与币种，以及是否为测试链接；
- 状态：待支付、确认中、已开通、支付失败、已过期、待人工处理或已处理；
- 已开通的订单另含订阅的开始与结束时间。

客户 SHALL 可以按 Stripe 付款会话查询支付结果。系统 MAY 向 Stripe 读取该会话以找到对应的订单，但 SHALL NOT 因此开通订阅。会话对应的订单不属于当前租户，或找不到对应订单时，SHALL 返回 HTTP 404。

#### Scenario: AC-FR-SYS-180-01 客户查看支付订单
- **GIVEN** 组织 O 有一份已开通与一份已过期的订单
- **WHEN** O 的 owner 查看支付订单
- **THEN** 两份都显示档位、周期、金额、状态；已开通的另显示订阅的开始与结束时间

#### Scenario: AC-FR-SYS-180-02 付款后查询结果
- **GIVEN** 组织 O 的一份订单已付款，付款通知尚未到达
- **WHEN** O 的 owner 按付款会话查询，以及组织 P 的 owner 按同一付款会话查询
- **THEN** O 的 owner 看到该订单，状态为"待支付"或"确认中"，订阅未开通；P 的 owner 得到 HTTP 404

### Requirement: FR-SYS-181 后台处理支付订单
平台 admin SHALL 可以：
- **列出付款：** 按状态列出全部在线支付订单与没有租户的付款，包括租户、发起人、档位、周期、金额与币种、测试或正式、Stripe 付款会话与付款标识、状态、待人工处理的原因与各个时间；
- **重新核对：** 向 Stripe 重新读取付款会话，按 FR-SYS-178 与 FR-SYS-179 的同样规则处理，用于通知丢失或延迟的情形。重新核对 SHALL 不会重复开通；
- **标记已处理：** 对"待人工处理"的付款填写处理说明（必填）后标记为"已处理"，例如已在 Stripe 中退款或已手动设定订阅。标记已处理 SHALL NOT 改变订阅。

这些操作只接受后台会话。

#### Scenario: AC-FR-SYS-181-01 通知丢失时重新核对
- **GIVEN** 一份订单在 Stripe 中已付款，系统没有收到通知
- **WHEN** 平台 admin 重新核对两次
- **THEN** 第一次后订单"已开通"并有一段订阅；第二次不再新增订阅

#### Scenario: AC-FR-SYS-181-02 标记已处理
- **GIVEN** 一笔"待人工处理"的付款
- **WHEN** 平台 admin 不填说明标记已处理，以及填写"已在 Stripe 全额退款"后标记已处理
- **THEN** 前者返回 HTTP 400 并指出说明字段；后者成功，状态为"已处理"并显示该说明，订阅不变

#### Scenario: AC-FR-SYS-181-03 只接受后台会话
- **GIVEN** 一个有效的客户会话
- **WHEN** 调用重新核对或标记已处理的后台接口
- **THEN** 被拒绝（HTTP 401 或 403），付款不变

### Requirement: FR-SYS-182 在线支付的配置与安全
在线支付 SHALL 只使用两项服务端配置：Stripe 密钥与通知签名密钥。系统 SHALL NOT 另设区分测试或正式的运行模式配置，测试与正式 SHALL 以 Stripe 返回的链接与付款会话属性为准。测试链接的订单 SHALL 在客户与后台页面上标为测试。

任一项未配置时：
- 客户 SHALL 看不到在线支付；
- 发起在线支付与配置支付链接 SHALL 返回 HTTP 503 与错误码 `payments_not_configured`；
- 通知接口 SHALL 返回 HTTP 503；
- 未设价周期仍可申请，已有申请的审批不受影响。

发起在线支付或配置链接时无法连接 Stripe，SHALL 返回 HTTP 503，不建立订单，配置不变。

两项凭据 SHALL 只在服务端使用，SHALL NOT 出现在任何接口响应、页面、日志或操作日志中；后台 SHALL 只显示它们是否已配置。

#### Scenario: AC-FR-SYS-182-01 未配置 Stripe
- **GIVEN** 服务端没有配置 Stripe 密钥
- **WHEN** 客户打开套餐目录并发起在线支付，平台 admin 配置支付链接
- **THEN** 套餐目录中没有可在线支付的档位；发起与配置都返回 HTTP 503 与 `payments_not_configured`；未设价周期的申请仍可提交

#### Scenario: AC-FR-SYS-182-02 凭据不外露
- **GIVEN** 服务端已配置两项 Stripe 凭据
- **WHEN** 平台 admin 查看支付配置，以及在一次付款处理后查看操作日志
- **THEN** 只显示"已配置"，任何响应与日志中都没有凭据的内容

#### Scenario: AC-FR-SYS-182-03 Stripe 暂时不可用
- **GIVEN** 服务端无法连接 Stripe
- **WHEN** owner 发起在线支付
- **THEN** 返回 HTTP 503，不建立订单
