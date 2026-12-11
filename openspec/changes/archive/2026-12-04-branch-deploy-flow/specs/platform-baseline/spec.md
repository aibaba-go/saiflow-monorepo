# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: FR-PLAT-005 手动触发部署`
- TO: `### Requirement: FR-PLAT-005 部署触发与发布分支`

## MODIFIED Requirements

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
