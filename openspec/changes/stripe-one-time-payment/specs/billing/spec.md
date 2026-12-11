# Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-030 套餐目录
系统 SHALL 有四档套餐：Kinder、Starter、Intermediate、Advance。每档 SHALL 有每月扫描配额、成员人数上限、按月价与按年价（泰铢），初始值如下：

| 档位 | 每月扫描配额 | 成员人数上限 | 按月价 | 按年价 | 适用的租户 |
|---|---:|---|---:|---:|---|
| Kinder | 1,000 | 1 | 未设定 | 888 | 个人租户、游客临时租户 |
| Starter | 5,000 | 2 | 599 | 5,990 | 组织 |
| Intermediate | 10,000 | 5 | 未设定 | 未设定 | 组织 |
| Advance | 100,000 | 不限 | 未设定 | 未设定 | 组织 |

价格"未设定"表示联系销售询价。价格用于展示，也用于核对正式支付链接的金额（FR-SYS-174）。未设价周期 SHALL 可申请线下处理（FR-SYS-032）；已设价周期 SHALL 通过符合 FR-SYS-175、FR-SYS-176 的链接在线付款。实际收款金额以 Stripe 支付链接为准；系统 SHALL NOT 自行按价格计算金额或发起收费。

平台 admin SHALL 可以通过后台接口查看套餐目录，并修改：
- 每档的每月扫描配额：不小于 1 的整数；
- Starter、Intermediate、Advance 的成员人数上限：不小于 1 的整数，或不限；
- 每档的按月价与按年价：不小于 0、最多两位小数的金额，或未设定。

Kinder 的成员人数上限 SHALL 固定为 1，不可修改。

客户（含游客）SHALL 可以查看套餐目录：每档的档位、每月扫描配额、成员人数上限、按月价、按年价与适用的租户类型。

修改 SHALL 对已有订阅立即生效。档位的增减与适用的租户类型 SHALL NOT 能在运行期修改。

#### Scenario: AC-FR-SYS-030-01 查看套餐目录
- **GIVEN** 一个刚部署的系统
- **WHEN** 平台 admin 查看套餐目录
- **THEN** 返回四档套餐及上表中的每月扫描配额、成员人数上限、价格与适用的租户

#### Scenario: AC-FR-SYS-030-02 修改配额对已有订阅立即生效
- **GIVEN** 组织 O 订阅了 Starter，本月已用 4,000 次
- **WHEN** 平台 admin 把 Starter 的每月扫描配额改为 4,500，随后 O 查询用量
- **THEN** O 本月的配额为 4,500，剩余 500

#### Scenario: AC-FR-SYS-030-03 Kinder 的成员人数上限不可修改
- **GIVEN** 平台 admin
- **WHEN** 把 Kinder 的成员人数上限改为 3
- **THEN** 返回 HTTP 400 并指出成员人数上限字段，Kinder 不变

#### Scenario: AC-FR-SYS-030-04 数值校验
- **GIVEN** 平台 admin
- **WHEN** 把某档的每月扫描配额改为 0、负数或非整数，或把成员人数上限改为 0
- **THEN** 返回 HTTP 400 并指出出错的字段，套餐不变

#### Scenario: AC-FR-SYS-030-05 只接受后台会话
- **GIVEN** 一个有效的客户会话
- **WHEN** 调用修改套餐的后台接口
- **THEN** 被拒绝（HTTP 401 或 403），套餐不变

#### Scenario: AC-FR-SYS-030-06 修改价格
- **GIVEN** 平台 admin
- **WHEN** 把 Intermediate 的按月价设为 1,290，随后把它清除为未设定
- **THEN** 套餐目录中 Intermediate 的按月价先为 1,290，之后为未设定；其他档位不变

#### Scenario: AC-FR-SYS-030-07 价格校验
- **GIVEN** 平台 admin
- **WHEN** 把某档价格设为负数、超过两位小数的金额或非数字
- **THEN** 返回 HTTP 400 并指出出错的字段，套餐不变

#### Scenario: AC-FR-SYS-030-08 客户查看套餐目录
- **GIVEN** 一个游客会话或已登录用户
- **WHEN** 查看套餐目录
- **THEN** 返回四档套餐的档位、每月扫描配额、成员人数上限、按月价、按年价与适用的租户类型，不需要后台会话

#### Scenario: AC-FR-SYS-030-09 价格与在线付款
- **GIVEN** Starter 按月价为 599，Starter 按月配置了 599 泰铢的正式支付链接
- **WHEN** 组织 O 的 owner 在线支付 Starter 按月
- **THEN** Stripe 收取 599 泰铢；系统没有在 Stripe 之外另行计算或收取金额

### Requirement: FR-SYS-012 订阅与到期即停
每个租户 SHALL 最多有一个当前订阅，包含档位、开通周期（按月或按年）、开始时间与结束时间。当前时间处于开始与结束之间时，订阅 SHALL 视为有效。

每次开通、续费或改档 SHALL 保留一段记录，含档位、开通周期、开始与结束时间与来源。来源为以下之一：
- 自动开通；
- 平台 admin 设定；
- 批准申请；
- 在线支付。

**自动开通：**
- 个人租户与游客临时租户 SHALL 在建立时自动开通一个月 Kinder，自建立时起算。
- 组织成立时 SHALL NOT 自动开通订阅。

**平台 admin 设定订阅：** 平台 admin SHALL 可以为租户设定订阅（档位、开通周期、开始与结束时间）。默认开始与结束时间为：
- 设定的档位与当前有效订阅相同时，从当前结束时间起顺延一个周期；
- 否则从设定时起算一个周期。

admin 可以改成其他日期，但结束时间 SHALL 晚于开始时间。

**在线支付开通：** 付款经核对后（FR-SYS-178），系统 SHALL 以系统为操作者开通订单的档位与周期。开始与结束时间 SHALL 使用上述默认规则，SHALL 符合下列档位规则。

**档位规则（设定、申请与在线支付都适用）：**
- 个人租户与游客临时租户 SHALL 只能是 Kinder；组织 SHALL 只能是 Starter 及以上。
- 订阅有效期内 SHALL NOT 改为更低的档位；同档 SHALL 可以续。
- 订阅到期后 SHALL 可以选择任何适用的档位。

**到期即停：** 订阅到期或从未开通时，系统 SHALL 拒绝新建识别（FR-SYS-013 的预占被拒绝），SHALL NOT 阻止读取已有的单据与结果。

#### Scenario: AC-FR-SYS-012-01 个人与游客租户自动开通一个月 Kinder
- **GIVEN** 一个刚完成首次 LINE 登录的用户，以及一个刚建立的游客会话
- **WHEN** 分别查询各自租户的订阅
- **THEN** 都是 Kinder，按月，有效期自租户建立起一个月

#### Scenario: AC-FR-SYS-012-02 组织成立时没有订阅
- **GIVEN** 一个刚获批准成立的组织 O
- **WHEN** O 的成员查询订阅
- **THEN** O 没有订阅；免费额度见 FR-SYS-031

#### Scenario: AC-FR-SYS-012-03 admin 设定组织订阅
- **GIVEN** 一个没有订阅的组织 O
- **WHEN** 平台 admin 为 O 设定按年的 Starter，不填日期
- **THEN** O 有有效的 Starter 订阅，自设定时起一年；保留一段来源为 admin 设定的记录

#### Scenario: AC-FR-SYS-012-04 同档续费顺延
- **GIVEN** 组织 O 的 Starter 订阅还剩 10 天到期
- **WHEN** 平台 admin 为 O 设定按月的 Starter，不填日期
- **THEN** O 的订阅结束时间为原结束时间再加一个月；剩余 10 天不丢失

#### Scenario: AC-FR-SYS-012-05 档位规则
- **GIVEN** 一个个人租户、一个订阅为有效 Intermediate 的组织 O1、一个订阅已到期的组织 O2
- **WHEN** 平台 admin 为个人租户设定 Starter，为 O1 设定 Starter，为 O2 设定 Kinder，为 O2 设定 Starter
- **THEN** 前三次返回 HTTP 400 并指出档位字段，订阅不变；最后一次成功

#### Scenario: AC-FR-SYS-012-06 结束时间必须晚于开始时间
- **GIVEN** 一个组织 O
- **WHEN** 平台 admin 设定订阅时，结束时间早于或等于开始时间
- **THEN** 返回 HTTP 400 并指出结束时间字段，订阅不变

#### Scenario: AC-FR-SYS-012-07 到期即停但可读
- **GIVEN** 一个订阅已到期的个人租户，其中已有单据数据
- **WHEN** 用户新建识别，以及读取已有数据
- **THEN** 新建识别被拒绝，返回 HTTP 402 与错误码 `plan_expired`；读取成功

#### Scenario: AC-FR-SYS-012-08 订阅记录保留历史
- **GIVEN** 组织 O 先后被设定 Starter（按月）与 Intermediate（按年）
- **WHEN** 平台 admin 查看 O 的订阅记录
- **THEN** 按时间顺序有两段记录，各有档位、开通周期、开始与结束时间与来源

#### Scenario: AC-FR-SYS-012-09 在线支付开通的记录
- **GIVEN** 一个订阅已到期的个人租户
- **WHEN** 本人在线支付 Kinder 按年，付款经核对
- **THEN** 新增一段 Kinder，按年，自开通时起一年，来源为"在线支付"

### Requirement: FR-SYS-032 续费与开通申请
以下人员 SHALL 可以为当前租户提交续费或开通申请：
- 个人租户：本人；
- 组织：owner 与持有"套餐申请"权限点的成员。

申请内容为目标档位、开通周期（按月或按年）与选填的备注（不超过 512 个字符），SHALL 符合 FR-SYS-012 的档位规则。仅当目标档位的所选周期未设价时 SHALL 接受新申请；已设价（含零价）SHALL 返回 HTTP 409 `plan_period_priced`，不创建申请。同一租户同一时间 SHALL 最多有一条待审批的申请。申请人 SHALL 可以查看本租户的申请及其状态与驳回原因。

平台 admin SHALL 可以：
- 按状态列出申请；
- 在线下收款后批准申请，批准即按 FR-SYS-012 为该租户设定订阅，可以修改默认的开始与结束时间；
- 填写原因驳回申请。

游客 SHALL NOT 提交申请。价格变化 SHALL NOT 改变已有申请的状态或审批能力。

#### Scenario: AC-FR-SYS-032-01 提交并批准
- **GIVEN** 组织 O 的 owner，O 没有订阅，Intermediate 按月未设价
- **WHEN** 提交按月的 Intermediate 申请，随后平台 admin 批准
- **THEN** 提交后有一条待审批的申请；批准后 O 有有效的 Intermediate 订阅，申请状态为已批准，订阅记录的来源为该申请

#### Scenario: AC-FR-SYS-032-02 档位规则
- **GIVEN** 订阅为有效 Intermediate 的组织 O 的 owner，以及一个个人租户的用户
- **WHEN** 前者申请 Starter，后者申请 Starter
- **THEN** 都返回 HTTP 400 并指出档位字段，不产生申请

#### Scenario: AC-FR-SYS-032-03 已有待审批申请
- **GIVEN** 组织 O 已有一条待审批申请
- **WHEN** 再次提交未设价的周期
- **THEN** 返回 HTTP 409

#### Scenario: AC-FR-SYS-032-04 驳回
- **GIVEN** 一条待审批申请
- **WHEN** 平台 admin 不填原因驳回，以及填写原因驳回
- **THEN** 前者返回 HTTP 400；后者成功，订阅不变，申请人看到驳回原因，并可以重新提交未设价的周期

#### Scenario: AC-FR-SYS-032-05 没有权限不能申请
- **GIVEN** 组织 O 中一名角色不含"套餐申请"的成员，以及一个游客
- **WHEN** 分别提交申请
- **THEN** 前者返回 HTTP 403，游客返回 HTTP 401，都不产生申请

#### Scenario: AC-FR-SYS-032-06 同一申请只能处理一次
- **GIVEN** 一条已批准或已驳回的申请
- **WHEN** 平台 admin 再次批准或驳回
- **THEN** 返回 HTTP 409，订阅不变

#### Scenario: AC-FR-SYS-032-07 拒绝已设价的周期
- **GIVEN** Kinder 月付未设价，年付已设价，无待审批申请
- **WHEN** 客户直接调用申请接口提交年付，再提交月付
- **THEN** 年付返回 HTTP 409 且不创建申请；月付创建待审批申请

### Requirement: FR-SYS-034 计费操作写入操作日志
以下每个改变状态的操作 SHALL 按 FR-SYS-003 写入操作日志，记录操作者、时间、操作类型、操作对象与结果：
- 套餐的修改；
- 订阅的自动开通、admin 设定与在线支付开通（操作者为系统）；
- 免费额度的发放；
- 续费与开通申请的提交、批准与驳回；
- 免费额度两个参数的修改；
- 支付链接的配置、替换与清除；
- 在线支付订单的建立；
- 付款转为"待人工处理"（操作者为系统）；
- 平台 admin 的重新核对、取消订单与标记已处理。

取消订单 SHALL 保留原订单并记录取消时间与平台 admin；重复取消 SHALL NOT 重复记录成功的状态变化。操作日志 SHALL 不含 Stripe 凭据。

扫描次数的预占与退还 SHALL 有可追溯的记录（所属租户、关联的识别、次数、来自免费额度与月配额的各自数量、时间），但 SHALL NOT 每次都写入操作日志。

#### Scenario: AC-FR-SYS-034-01 记录计费操作
- **GIVEN** 平台 admin 修改 Starter 的配额，组织 O 的 owner 提交申请，admin 批准
- **WHEN** 查询操作日志
- **THEN** 按时间顺序有这 3 个操作的记录，每条都有操作者、时间、操作类型、操作对象与结果

#### Scenario: AC-FR-SYS-034-02 预占与退还可追溯
- **GIVEN** 为组织 O 的一份识别预占 8 页，随后退还
- **WHEN** 平台 admin 查看 O 的预占记录
- **THEN** 有该识别的一条预占记录，含 8 次、来源拆分、预占时间与退还时间

#### Scenario: AC-FR-SYS-034-03 记录在线支付操作
- **GIVEN** 平台 admin 为 Starter 按月配置链接，组织 O 的 owner 发起在线支付，付款经核对后开通
- **WHEN** 查询操作日志
- **THEN** 按时间顺序有支付链接配置（操作者为 admin）、订单建立（操作者为用户）与在线支付开通（操作者为系统）的记录，均不含 Stripe 凭据

#### Scenario: AC-FR-SYS-034-04 记录取消订单
- **GIVEN** 平台 admin 成功取消一份未付款订单，随后重复提交取消
- **WHEN** 查询订单及操作日志
- **THEN** 原订单保留取消时间与操作者；只有一次成功取消的状态变化记录，含 admin、时间、订单对象与结果，不含 Stripe 凭据，也没有新增订阅或配额调整记录
