# Proposal

## Why

现在部署只能手动触发，而且 `develop` 既是集成分支，也是唯一能部署的分支（db-intranet-access）。负责人 2026-12-04 决定：推送到 `develop` 后，测试环境应该自动更新；生产只从单独的 `release` 分支发布，而且仍然必须由人手动触发。这样合并到 `develop` 的工作会自动上测试环境，生产仍保留人工确认这一关。

## What Changes

- FR-PLAT-005 改名为"部署触发与发布分支"，按分支区分部署方式：
  - 推送到 `develop`，且该提交的 CI 通过后，系统自动把这个提交部署到测试环境。CI 未通过就不部署。
  - 自动部署时，如果 `develop` 已经有了更新的提交，旧提交就不再部署，测试环境不会被旧版本覆盖。
  - 测试环境仍可手动部署（例如重新部署），但只接受 `develop` 上的提交。
  - 生产只能手动部署，只接受 `release` 上 CI 已通过的提交。推送到 `release` 只运行 CI，不部署。
  - 推送到功能分支或 worktree 分支、开 PR 或在 PR 上推送提交，都不会部署。
  - 自动部署永远不会部署到生产。
- AC-FR-PLAT-005-01（标题不变）的内容改为"推送到 `develop`、`release` 以外的分支或 PR 不触发部署"，新增 AC-10 到 AC-14。AC-02 到 AC-06 保持不变。
- 编号修正（负责人 2026-12-04 确认）：未归档的 `promote-new-production` 已定义 AC-07 目标隔离、AC-08 安全默认值（工作流测试在引用），但没有合并进主 spec；`db-intranet-access` 归档时又把"本环境专用内网可以连接数据库"编为 AC-07。本变更保留前者的 AC-07、AC-08 并把它们带进主 spec；内网一条改为 AC-09（主 spec 与代码注释已先行改号；已归档的 `db-intranet-access` 作为历史不改）。以后归档 `promote-new-production` 时不再合并它的 spec delta（其内容基于旧版 FR-PLAT-005）。
- 本变更在 TEST 验收通过后，从 `develop` 创建 `release` 分支。
- 一并修订 ADR-008 的"部署"一行、`docs/deployment/README.md` 的部署步骤，以及 ADR-006 发布分支一节的说明。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `platform-baseline`：FR-PLAT-005 改名，并修改部署的触发方式与允许部署的分支；AC-01 改写，新增 AC-10 到 AC-14。

## Impact

- CI 与部署工作流：CI 增加在推送到 `release` 时运行；部署增加"`develop` 上 CI 成功后自动部署到测试环境"这一触发方式；部署时按目标环境检查分支（测试只接受 `develop`，生产只接受 `release`）。
- 应用代码、接口、数据模型、服务器配置都不变；测试与生产服务器上的 `.env` 不需要改。
- 风险：合并到 `develop` 的提交只要 CI 通过就会上测试环境，测试环境出问题时需要手动回滚（重新部署某个旧的 `develop` 提交，或在 `develop` 上回退后再自动部署）。测试环境和生产完全隔离（ADR-008），所以生产不受影响。
- 团队约定：功能分支或 worktree 分支先合并到 `develop`；准备发布生产时，把 `develop` 合并到 `release`，再手动部署生产。

## 非目标（Non-goals）

- 不做生产自动部署。
- 不设置 GitHub 分支保护规则或 Environment 审批规则（如需要，另行决定）。
- 不定义 `release` 上热修复如何回到 `develop` 的流程（见 Open questions）。
- 不改变部署本身的步骤（构建、备份、迁移、Compose 更新、健康检查）。

## Open questions

1. **生产热修复：** 生产出问题时，是直接在 `release` 上修复再合并回 `develop`，还是一律先修 `develop` 再合并到 `release`？本提案假设一律先修 `develop`，不在 `release` 上直接开发。
2. **手动部署测试环境时选哪个提交：** 本提案假设手动触发部署的是 `develop` 当前最新的提交（GitHub 手动触发只能选分支）。如果需要重新部署某个旧提交，是否要支持指定提交？本提案假设暂不支持，回滚靠在 `develop` 上回退。
3. **自动部署失败的通知：** 本提案假设只依赖 GitHub 自带的失败通知，不另加 LINE 或邮件通知。
