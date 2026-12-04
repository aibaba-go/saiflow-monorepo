# platform-baseline Specification

## Purpose

平台基线：所有后续功能共用的后端与前端基础行为，包括健康检查、统一错误响应、配置与凭据加载、前端经生成的接口客户端调用后端、只能手动触发且只部署通过 CI 的提交的部署方式，以及数据库的每日备份。

## Requirements

### Requirement: FR-PLAT-001 健康检查
后端 SHALL 提供一个无需登录的健康检查接口，返回服务状态、所部署的版本标识（提交哈希）以及系统数据库（PostgreSQL）的连通性。数据库不可用时，健康检查 SHALL 在 5 秒内返回失败状态，而不是一直等待。响应 SHALL NOT 包含连接串、主机地址、用户名、口令或异常堆栈。

#### Scenario: AC-FR-PLAT-001-01 数据库可用
- **GIVEN** 后端已启动，系统数据库可连接
- **WHEN** 调用健康检查接口
- **THEN** 返回 HTTP 200，服务状态为正常，数据库连通性为正常，并包含版本标识

#### Scenario: AC-FR-PLAT-001-02 数据库不可用
- **GIVEN** 后端已启动，系统数据库无法连接或不响应
- **WHEN** 调用健康检查接口
- **THEN** 在 5 秒内返回 HTTP 503，服务状态为降级，数据库连通性为失败

#### Scenario: AC-FR-PLAT-001-03 不泄露敏感信息
- **GIVEN** 系统数据库连接失败，底层错误信息中包含主机地址与用户名
- **WHEN** 调用健康检查接口
- **THEN** 响应正文中不出现主机地址、用户名、口令、连接串或异常堆栈

### Requirement: FR-PLAT-002 统一错误响应
后端的所有错误响应（HTTP 4xx 与 5xx）SHALL 使用同一种结构，包含机器可读的错误码、供前端本地化显示的消息键（NFR-USAB-004）和请求 ID；参数校验错误 SHALL 另外列出出错的字段。错误响应 SHALL NOT 包含异常堆栈或内部异常文本。同一请求 ID SHALL 出现在该请求的服务端日志中，以便排查。

#### Scenario: AC-FR-PLAT-002-01 不存在的接口
- **WHEN** 调用一个不存在的接口路径
- **THEN** 返回 HTTP 404，正文为统一错误结构，包含错误码、消息键与请求 ID

#### Scenario: AC-FR-PLAT-002-02 参数校验失败
- **GIVEN** 某接口要求一个必填参数
- **WHEN** 调用该接口时缺少该参数
- **THEN** 返回 HTTP 422，正文为统一错误结构，并列出缺失的字段名

#### Scenario: AC-FR-PLAT-002-03 未预期的内部错误
- **GIVEN** 处理请求时发生未预期的异常
- **WHEN** 客户端收到响应
- **THEN** 返回 HTTP 500，正文为统一错误结构，只含通用错误码、消息键与请求 ID，不含异常文本与堆栈；服务端日志中记录该请求 ID 与异常详情

### Requirement: FR-PLAT-003 配置与凭据加载
后端 SHALL 只从运行环境的环境变量读取配置（凭据来自服务器上只有管理员可读的环境变量文件）。缺少必需配置时，后端 SHALL 拒绝启动，并在启动错误中列出缺失配置的名称。代码与镜像中 SHALL NOT 存在任何凭据的默认值，日志与接口响应 SHALL NOT 输出凭据的值。

#### Scenario: AC-FR-PLAT-003-01 缺少必需配置
- **GIVEN** 运行环境中没有提供数据库口令
- **WHEN** 启动后端
- **THEN** 后端启动失败，错误信息列出缺失配置的名称

#### Scenario: AC-FR-PLAT-003-02 凭据不出现在输出中
- **GIVEN** 后端以完整配置启动，数据库口令为一个已知的测试值
- **WHEN** 后端启动并处理健康检查请求
- **THEN** 启动日志、请求日志与健康检查响应中都不出现该口令的值

### Requirement: FR-PLAT-004 前端经生成的接口客户端调用后端
LINE 小程序、web-pc 企业版与 web-pc admin 后台 SHALL 只通过由后端接口描述自动生成的接口客户端调用后端，不手写第二份接口定义。CI SHALL 在仓库中的接口客户端与按当前后端重新生成的结果不一致时失败。每个前端 SHALL 显示后端健康检查的结果；后端不可达时 SHALL 显示明确的失败状态（NFR-REL-001）。

#### Scenario: AC-FR-PLAT-004-01 接口客户端过期
- **GIVEN** 后端接口描述发生变化，但仓库中的接口客户端没有重新生成
- **WHEN** CI 运行
- **THEN** CI 失败，并指出接口客户端与后端不一致

#### Scenario: AC-FR-PLAT-004-02 前端显示后端状态
- **GIVEN** 后端健康检查返回正常
- **WHEN** 打开 LINE 小程序、web-pc 企业版或 web-pc admin 后台的首页
- **THEN** 页面显示后端状态为正常及其版本标识

#### Scenario: AC-FR-PLAT-004-03 后端不可达
- **GIVEN** 后端不可达或健康检查返回失败
- **WHEN** 打开任一前端的首页
- **THEN** 页面显示明确的失败状态，不显示为正常

### Requirement: FR-PLAT-005 部署触发与发布分支
推送到 `develop` 的提交在 CI 通过后 SHALL 自动部署到测试环境；当 `develop` 已有更新的提交时，系统 SHALL NOT 自动部署较旧的提交。测试环境 SHALL 也可以由人手动部署，但手动部署 SHALL 只接受 `develop` 上的提交。生产环境 SHALL 只能由人手动部署，SHALL 只接受 `release` 上的提交；自动部署 SHALL NOT 部署到生产。推送到其他分支、推送到 `release`、开 PR 或向 PR 推送提交 SHALL NOT 触发部署。部署 SHALL 只接受 CI 已通过的提交。仓库内容 SHALL NOT 包含私钥、服务账号密钥或其他凭据；部署所需的凭据 SHALL 只保存在 CI 平台的加密 Secrets 中；服务器上 SHALL NOT 长期保存镜像仓库凭据。系统数据库 SHALL NOT 可从公网访问；系统数据库 SHALL 只接受来自本机 Docker 内部网络和本环境专用内网的连接（ADR-012）。部署 SHALL 在后端健康检查（含数据库连通性）以及三个前端地址的健康检查都返回正常后才报告成功，否则报告失败。

#### Scenario: AC-FR-PLAT-005-01 推送不触发部署
- **WHEN** 向 `develop` 和 `release` 以外的分支推送提交，或开 PR、向 PR 推送提交
- **THEN** 不发生任何部署

#### Scenario: AC-FR-PLAT-005-02 拒绝未通过 CI 的提交
- **GIVEN** 某提交的 CI 未通过或尚未完成
- **WHEN** 有人手动触发部署该提交
- **THEN** 部署被拒绝，不构建、不发布任何服务

#### Scenario: AC-FR-PLAT-005-03 部署后健康检查失败
- **GIVEN** 新版本已在服务器上启动，但后端无法连接系统数据库
- **WHEN** 部署流程执行发布后的健康检查
- **THEN** 部署报告失败，并给出健康检查的结果

#### Scenario: AC-FR-PLAT-005-04 仓库中没有凭据
- **WHEN** 检查仓库内容与 CI 配置
- **THEN** 不存在私钥、服务账号密钥或其内容；部署用的 SSH 私钥只出现在 CI 平台的加密 Secrets 中

#### Scenario: AC-FR-PLAT-005-05 镜像仓库凭据不留在服务器上
- **GIVEN** 一次部署已结束（成功或失败）
- **WHEN** 检查服务器上部署账号的 Docker 登录凭据
- **THEN** 其中没有镜像仓库的凭据

#### Scenario: AC-FR-PLAT-005-06 数据库不对公网开放
- **GIVEN** 服务已部署
- **WHEN** 从服务器以外的网络尝试连接服务器的数据库端口
- **THEN** 连接失败

#### Scenario: AC-FR-PLAT-005-07 目标隔离
- **WHEN** 人手动选择 test 或 production 部署
- **THEN** 工作流只使用所选 Environment 的目标服务器和凭据，不更新另一环境；同一提交不同目标的镜像标签不相同

#### Scenario: AC-FR-PLAT-005-08 安全默认值
- **WHEN** 人触发手动部署但没有改变默认目标
- **THEN** 部署目标为 test，不触碰生产

#### Scenario: AC-FR-PLAT-005-09 本环境专用内网可以连接数据库
- **GIVEN** 服务已部署在本环境的一台服务器上（开发/测试环境为 `dev-saiflow-01`，内网 IP 172.16.1.151），本环境专用内网中还有另一台服务器（开发/测试环境为 `dev-saiflow-02`）
- **WHEN** 从另一台服务器经内网 IP 连接数据库端口，再从公网经公网 IP 连接同一端口
- **THEN** 经内网 IP 的连接可以建立；经公网 IP 的连接失败

#### Scenario: AC-FR-PLAT-005-10 推送到 develop 后自动部署到测试环境
- **GIVEN** 有人向 `develop` 推送了一个提交，且没有人手动触发部署
- **WHEN** 该提交的 CI 全部通过
- **THEN** 系统把该提交部署到测试环境，不部署到生产；部署结果按 AC-FR-PLAT-005-03 的健康检查报告

#### Scenario: AC-FR-PLAT-005-11 develop 上 CI 未通过时不自动部署
- **GIVEN** 有人向 `develop` 推送了一个提交
- **WHEN** 该提交的 CI 未通过
- **THEN** 不发生任何部署，测试环境保持原来的版本

#### Scenario: AC-FR-PLAT-005-12 不自动部署过时的提交
- **GIVEN** 提交 A 和较新的提交 B 先后推送到 `develop`
- **WHEN** 提交 A 的 CI 在提交 B 已成为 `develop` 最新提交之后才通过
- **THEN** 系统不自动部署提交 A；测试环境最终运行提交 B（B 的 CI 通过后）

#### Scenario: AC-FR-PLAT-005-13 手动部署按目标环境限制分支
- **WHEN** 有人手动触发部署：分别选择 `develop` 部署到测试环境、`release` 部署到生产、`release` 部署到测试环境、`develop` 部署到生产、其他分支部署到任一环境
- **THEN** 前两种部署被接受（仍须满足 AC-FR-PLAT-005-02）；其余部署被拒绝，不构建、不发布任何服务

#### Scenario: AC-FR-PLAT-005-14 推送到 release 只运行 CI
- **WHEN** 向 `release` 推送提交
- **THEN** CI 运行，但不发生任何部署；生产只在有人手动触发后才部署

### Requirement: FR-PLAT-006 数据库每日备份
系统 SHALL 每天自动导出一次系统数据库的完整备份。备份 SHALL 在服务器本地保留 7 天，超过 7 天的本地备份 SHALL 被删除。每次导出完成后，系统 SHALL 立即把该备份复制到对象存储中一个与业务数据分开的备份桶；备份桶中的备份 SHALL 保留 30 天后自动删除。导出或复制失败时，系统 SHALL 记录失败日志并保留已经得到的本地备份。备份 SHALL 能够恢复为一个可用的数据库（NFR-DATA-005）。

#### Scenario: AC-FR-PLAT-006-01 每日导出并复制
- **GIVEN** 系统数据库正常运行
- **WHEN** 每日备份运行
- **THEN** 服务器本地生成一份带日期的备份，且同一份备份出现在备份桶中

#### Scenario: AC-FR-PLAT-006-02 本地只保留 7 天
- **GIVEN** 服务器本地存在 8 天前与 6 天前的备份
- **WHEN** 每日备份运行
- **THEN** 8 天前的备份被删除，6 天前的备份仍在

#### Scenario: AC-FR-PLAT-006-03 复制失败
- **GIVEN** 备份桶不可写
- **WHEN** 每日备份运行
- **THEN** 本地备份仍然保留，本次运行以失败结束并在日志中记录复制失败

#### Scenario: AC-FR-PLAT-006-04 可以恢复
- **GIVEN** 一份每日备份
- **WHEN** 把它恢复到一个空的数据库
- **THEN** 恢复成功，恢复后的数据库中存在 schema `saiflow_v3` 及其迁移版本记录
