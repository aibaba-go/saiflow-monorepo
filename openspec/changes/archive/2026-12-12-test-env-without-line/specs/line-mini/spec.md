# Spec Delta

## MODIFIED Requirements

### Requirement: FR-SYS-040 启动与身份恢复
LINE 小程序打开时 SHALL 先显示品牌等待画面，然后：
- 有有效的应用会话（已登录用户或游客）时，SHALL 直接进入主界面；
- 没有有效会话时，SHALL 建立游客会话后进入主界面。

LIFF 中残留的 LINE 登录状态 SHALL NOT 被当作登录许可：只有用户在本次打开中明确选择登录，小程序才用 LINE 身份登录。LIFF 初始化在 20 秒内没有完成或失败时，小程序 SHALL 显示可重试的提示，SHALL NOT 停在空白或无限等待。建立游客会话失败（含后端的游客数量限制）时，SHALL 显示对应的提示并提供重试。

小程序构建 SHALL 支持关闭 LINE 的构建开关（`VITE_LINE_LOGIN=off`）。关闭时，小程序 SHALL NOT 初始化 LIFF 或向 LINE 发出请求，SHALL NOT 调用 LINE 登录接口；启动 SHALL 按上述会话规则直接进入主界面；登录面板 SHALL 只提供邮箱登录与找回密码，SHALL NOT 显示 LINE 登录与 LINE 绑定入口；从 `register` 入口打开时 SHALL 显示登录面板。开关未设置或为其他值时，SHALL 保持 LINE 启用。部署 SHALL 只在测试环境关闭 LINE，生产环境的构建 SHALL 始终启用 LINE。

#### Scenario: AC-FR-SYS-040-01 有会话时直接进入
- **GIVEN** 用户上次已用 LINE 登录，会话仍有效
- **WHEN** 用户再次打开小程序
- **THEN** 显示品牌等待画面后进入主界面，"我的"页显示该用户的昵称，不经过 LINE 授权

#### Scenario: AC-FR-SYS-040-02 没有会话时成为游客
- **GIVEN** 用户第一次打开小程序，或会话已过期
- **WHEN** 小程序启动
- **THEN** 建立游客会话并进入主界面，"我的"页显示游客身份与"登录 / 注册"按钮

#### Scenario: AC-FR-SYS-040-03 残留的 LINE 状态不自动登录
- **GIVEN** 用户已退出登录，但 LIFF 中仍残留 LINE 登录状态
- **WHEN** 用户再次打开小程序
- **THEN** 以游客身份进入主界面，不调用 LINE 登录接口

#### Scenario: AC-FR-SYS-040-04 LIFF 初始化超时
- **GIVEN** LIFF 初始化 20 秒内没有完成
- **WHEN** 小程序启动
- **THEN** 显示"连接 LINE 失败"一类的提示与"重试"按钮；点击重试重新开始启动流程

#### Scenario: AC-FR-SYS-040-05 测试环境关闭 LINE
- **GIVEN** 小程序以 `VITE_LINE_LOGIN=off` 构建（测试环境）
- **WHEN** 用户在普通浏览器或 LINE 中打开小程序，并在"我的"页点击"登录 / 注册"
- **THEN** 不初始化 LIFF、不显示"连接 LINE 失败"，以游客进入主界面；登录面板只有邮箱登录与找回密码，没有 LINE 登录与绑定按钮；用邮箱登录成功后进入该用户身份

#### Scenario: AC-FR-SYS-040-06 生产环境始终启用 LINE
- **GIVEN** 部署工作流构建小程序
- **WHEN** 目标环境为 production
- **THEN** 构建传入的开关为启用，与仓库变量无关；目标环境为 test 时传入 `off`
