# Spec Delta

## ADDED Requirements

### Requirement: FR-ENTRY-028 接入应用内部 ID 展示
平台管理员查看接入应用列表时 SHALL 能看到每个应用真实的内部 `id`，以独立 ID 列展示，并与认证用 `appid` 明确区分；不得使用行号替代，也不得改变既有应用身份。列表 SHALL 保留 FR-ENTRY-027 的名称、完整凭据、状态、授权摘要、配额、最近调用及管理操作；新增列沿用既有 admin 主题和中文/英文要求。

#### Scenario: AC-FR-ENTRY-028-01 内部 ID 与 appid 不混淆
- **GIVEN** 测试应用 A 的内部 `id=2`、认证标识 `appid=app_demo`，平台管理员使用中文或英文界面
- **WHEN** 管理员查看接入应用列表并打开该应用的管理操作
- **THEN** 独立 ID 列显示 2，凭据区域仍显示完整 `app_demo` 和当前密钥，列标题按当前语言显示；编辑、轮换、启停和调用记录仍针对应用 A，不以内部 ID 替代 Header 的 appid

### Requirement: FR-ENTRY-029 按应用授权对生成调用示例
每个接入应用 SHALL 提供“调用示例”按钮，打开弹窗后以当前应用凭据和一组现有完整授权对生成可复制的 POST 请求文本。多组授权 SHALL 可按对切换，不单独组合租户与规则。示例 SHALL 遵循 FR-ENTRY-018：路径 `/api/integration/v1/query`、JSON Content-Type、Header 中的 `appid`/`appSecret`，正文包含所选授权的字符串 `tenantId`/`ruleCode` 及整数 `page=1`、`pageSize=100`，默认不传时间条件。无授权或读取失败 SHALL 不生成虚构请求；生成、切换与复制 SHALL 不执行查询或修改数据，不声称调用成功。弹窗 SHALL 遵循 FR-ENTRY-023 的凭据边界及 FR-ENTRY-027 的主题、语言、加载和失败反馈要求。

#### Scenario: AC-FR-ENTRY-029-01 单授权生成完整请求
- **GIVEN** 平台管理员打开应用 A，A 有当前 appid、当前 appSecret，以及租户 ID 9、规则编号 `R_ABCDEFGH` 的唯一授权对
- **WHEN** 管理员点击 A 的“调用示例”按钮
- **THEN** 弹窗生成 `POST /api/integration/v1/query` 文本，包含 `Content-Type: application/json` 和 A 的真实当前 Header 凭据；JSON 正文为 `{"ruleCode":"R_ABCDEFGH","tenantId":"9","page":1,"pageSize":100}`，不含内部应用 id、正文凭据、stepKey 或令牌交换步骤

#### Scenario: AC-FR-ENTRY-029-02 多授权切换保持成对
- **GIVEN** A 具有 `(T1,R1)`、`(T2,R1)` 与 `(T2,R2)` 三组授权，且 T1、T2 的租户 ID 不同
- **WHEN** 管理员在示例弹窗中依次选择三组授权
- **THEN** 选择项可辨识租户与规则，正文中的 tenantId 与 ruleCode 同时更新为所选授权对，Header 始终使用 A 的当前凭据；不能生成未授权的 `(T1,R2)`，也不根据 appid 或规则归属推导 tenantId

#### Scenario: AC-FR-ENTRY-029-03 空授权、加载与失败
- **GIVEN** 管理员使用中文或英文界面，应用没有授权，或当前应用信息正在加载或读取失败
- **WHEN** 管理员打开该应用的调用示例弹窗
- **THEN** 空授权显示配置授权的说明，加载中显示等待状态，读取失败显示可操作的错误反馈；均不提供虚构的可用请求、不显示另一应用的凭据，文案符合当前语言

#### Scenario: AC-FR-ENTRY-029-04 复制与生成不执行查询
- **GIVEN** 已生成合法请求文本，剪贴板写入分别成功或失败
- **WHEN** 管理员切换授权、复制完整示例并关闭弹窗
- **THEN** 写入成功时剪贴板包含当前完整请求并提示成功，失败时提示复制失败而非成功；全程不向查询接口发送请求，不修改应用、授权、密钥、规则或目标行，不把示例生成当作服务健康或查询成功证据

#### Scenario: AC-FR-ENTRY-029-05 当前密钥与管理员凭据边界
- **GIVEN** A 的密钥已轮换，管理员关闭后重新打开 A 的示例弹窗，另有仅持普通客户会话的组织 owner
- **WHEN** 管理员查看并复制示例，owner 尝试通过应用管理接口获取示例所需信息
- **THEN** 管理员获得最新当前密钥而非旧密钥，弹窗提示含密钥的示例不得公开分享；owner 的管理请求返回 401，不能获得凭据；服务端明文响应保持 no-store 与无密钥值的查看审计，前端不把示例或密钥写入持久浏览器存储或日志；规则接口详情的通用示例仍保留凭据占位值
