# Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-030 套餐目录
系统 SHALL 有 Kinder、Starter、Intermediate、Advance 四档，每档包含每月扫描配额、成员人数上限、按月／按年 THB 价格及适用租户，初始值如下：

| 档位 | 每月扫描配额 | 成员人数上限 | 按月价 | 按年价 | 适用租户 |
|---|---:|---|---:|---:|---|
| Kinder | 1,000 | 1 | 未设定 | 888 | 个人、游客临时租户 |
| Starter | 5,000 | 2 | 599 | 5,990 | 组织 |
| Intermediate | 10,000 | 5 | 未设定 | 未设定 | 组织 |
| Advance | 100,000 | 不限 | 未设定 | 未设定 | 组织 |

未设价表示联系销售，按 FR-SYS-032 申请；已设价周期只能按 FR-SYS-173～176 在线自动续费，不回退为申请。目录价格用于展示及核对正式 Price，不在 Stripe 外自行收款；实际金额来自用户授权的 Stripe Price。

平台 admin SHALL 可以修改每月配额（不小于 1 的整数）、Starter 及以上成员上限（不小于 1 整数或不限）和每档价格（不小于 0、最多两位小数或未设定）。Kinder 人数固定 1。客户含游客可读目录；档位及租户适用性不可运行期修改。

配额及成员上限修改 SHALL 对已有权益立即生效；目录改价影响新结账核对，不自动变更已授权 Stripe 周期价格或已有订单快照，按 FR-SYS-207 展示实际续费价。

#### Scenario: AC-FR-SYS-030-01 查看套餐目录
- **GIVEN** 刚部署的系统
- **WHEN** admin 查看
- **THEN** 返回四档及表中初始值

#### Scenario: AC-FR-SYS-030-02 修改配额对已有订阅立即生效
- **GIVEN** O 有有效 Starter，本月已用 4,000
- **WHEN** admin 改配额为 4,500
- **THEN** O 配额 4,500，剩余 500，不改变 Stripe 扣款周期

#### Scenario: AC-FR-SYS-030-03 Kinder 的成员人数上限不可修改
- **GIVEN** admin
- **WHEN** 改 Kinder 人数为 3
- **THEN** HTTP 400 并指出字段，目录不变

#### Scenario: AC-FR-SYS-030-04 数值校验
- **GIVEN** admin
- **WHEN** 配额为 0、负数、非整数，或人数为 0
- **THEN** HTTP 400 并指出字段，目录不变

#### Scenario: AC-FR-SYS-030-05 只接受后台会话
- **GIVEN** 有效客户会话
- **WHEN** 修改目录
- **THEN** HTTP 401 或 403，目录不变

#### Scenario: AC-FR-SYS-030-06 修改价格
- **GIVEN** admin
- **WHEN** Intermediate 月付设为 1,290，随后清除
- **THEN** 目录先为 1,290 后为未设定，其他档位不变

#### Scenario: AC-FR-SYS-030-07 价格校验
- **GIVEN** admin
- **WHEN** 价格负数、超过两位小数或非数字
- **THEN** HTTP 400 并指出字段，目录不变

#### Scenario: AC-FR-SYS-030-08 客户查看套餐目录
- **GIVEN** 游客或已登录用户
- **WHEN** 查看
- **THEN** 返回四档、配额、人数、月年价及适用性，不需后台会话

#### Scenario: AC-FR-SYS-030-09 价格与在线付款
- **GIVEN** Starter 月付为 598 THB，周期配置同价
- **WHEN** owner 确认订阅并在 Stripe 完成结账
- **THEN** Stripe 按该授权周期 Price 收款，SaiFlow 不另行计算或收款

#### Scenario: AC-FR-SYS-030-10 改价不更改已有扣款授权
- **GIVEN** 现有月付授权 598 THB
- **WHEN** admin 改目录为 650 并换新配置
- **THEN** 新结账按新价格核对，旧关系仍按原授权价，不能静默改为 650

### Requirement: FR-SYS-012 订阅与到期即停
每个租户 SHALL 最多有一个当前生效档位；本地权益记录包含档位、月／年周期、开始及结束时间，`开始时间 <= 当前时间 < 结束时间` 时有效。每次开通、续费或改档保留历史，来源为自动开通、平台 admin 设定、批准申请或在线支付。

个人和游客临时租户 SHALL 建立时自动开通一个月 Kinder，组织不自动开通。平台 admin SHALL 可设订阅，默认同档有效时从已有同档排队权益末尾顺延，否则从设定时起算一个周期；可指定日期，但结束必须晚于开始。

在线自动续费 SHALL 将扣款关系与本地权益分开。首次立即扣款起算，只有付款核对成功才按 Stripe 套餐账单真实服务周期发权益；后续同样按已付账单周期，不按旧记录末尾顺延。旧权益记录完整保留，可与新周期重叠，不退款、不折算、不累加天数。当前有效档位与整体连续覆盖 SHALL 按既有权益规则选择，不把某一 Stripe 周期结束误当成所有旧权益失效。

个人／游客只能 Kinder，组织只能 Starter 及以上；有效期不能降档，同档可续，到期后可选任何适用档位；在线有效期内跨档不允许。只有用户明确完成订阅结账才建立扣款授权，个人默认开通与 admin 设定不会自动授权扣款。

预约取消自动续费 SHALL 保留当前已付周期至结束，终止时不撤销已付或旧权益；续费失败不增加周期且无新宽限期。没有有效权益时拒绝新识别但历史可读；免费额度适用性继续按 FR-SYS-031/013 判断，不取消组织有效免费额度等既定例外。

#### Scenario: AC-FR-SYS-012-01 个人与游客租户自动开通一个月 Kinder
- **GIVEN** 新注册个人及新游客临时租户
- **WHEN** 查询
- **THEN** 各有从建立时起一个月 Kinder，没有 Stripe 自动扣款授权

#### Scenario: AC-FR-SYS-012-02 组织成立时没有订阅
- **GIVEN** 刚获准组织 O
- **WHEN** 查询
- **THEN** 没有默认订阅，免费额度遵守 FR-SYS-031

#### Scenario: AC-FR-SYS-012-03 admin 设定组织订阅
- **GIVEN** O 无订阅
- **WHEN** admin 设按年 Starter 不填日期
- **THEN** 自设定起一年，保留 admin 来源，不创建 Stripe 订阅或扣款授权

#### Scenario: AC-FR-SYS-012-04 同档续费顺延
- **GIVEN** O 的 Starter 剩 10 天
- **WHEN** admin 设同档月付不填日期
- **THEN** 原末尾再加一个月，不丢 10 天；这不改变 Stripe 已有账单日

#### Scenario: AC-FR-SYS-012-05 档位规则
- **GIVEN** 个人、有效 Intermediate 的 O1、已到期 O2
- **WHEN** admin 为个人设 Starter，为 O1 设 Starter，为 O2 设 Kinder，然后为 O2 设 Starter
- **THEN** 前三项 HTTP 400 且不变，最后成功

#### Scenario: AC-FR-SYS-012-06 结束时间必须晚于开始时间
- **GIVEN** O
- **WHEN** 结束时间早于或等于开始
- **THEN** HTTP 400 并指出结束字段，不改变权益

#### Scenario: AC-FR-SYS-012-07 到期即停但可读
- **GIVEN** 个人权益已到期并有历史单据
- **WHEN** 新建识别并读取历史
- **THEN** 新建 HTTP 402 `plan_expired`，历史读取成功，免费余量保留并暂停

#### Scenario: AC-FR-SYS-012-08 订阅记录保留历史
- **GIVEN** O 先被设 Starter 月付、Intermediate 年付
- **WHEN** admin 查历史
- **THEN** 保留两段档位、周期、日期和来源

#### Scenario: AC-FR-SYS-012-09 在线支付开通的记录
- **GIVEN** 个人已到期，Kinder 年付首账单已付且服务周期 S 至 E
- **WHEN** 核对
- **THEN** 新增 S 至 E 的在线支付权益，关联账单，不用处理时间另加一年

#### Scenario: AC-FR-SYS-012-10 首付与旧权益重叠
- **GIVEN** O 同档旧权益还剩 10 天且无在线关系
- **WHEN** 确认月付订阅并首付成功
- **THEN** 新周期立即开始，旧权益保留，不加 10 天，不折算退款，不重置扫描用量

#### Scenario: AC-FR-SYS-012-11 周期结束取消
- **GIVEN** 唯一有效权益为已付周期至 E，额度充足
- **WHEN** 在门户预约取消并经过 E
- **THEN** E 前可识别，E 后不再续扣且按到期规则停止，不删除历史

#### Scenario: AC-FR-SYS-012-12 失败但旧权益仍有效
- **GIVEN** 新周期续费失败或取消已生效，旧已付／admin 权益仍有效至 L
- **WHEN** L 前查询与识别
- **THEN** 按旧有效权益可用，不虚构新 Stripe 已付周期或额外宽限期
