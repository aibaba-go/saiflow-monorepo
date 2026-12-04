# branch-deploy-flow 验证记录

日期：2026-12-04。分支 `develop`，TEST 自动部署提交 `b264e2ef13acfca1de4d5db0ecb2b17708d4a89a`。没有部署生产（首次从 `release` 发布生产不在本变更内）。

## 授权与操作

- 负责人 2026-12-04 授权 plan.md Task 4 全部步骤：推送 `develop`（触发自动部署 test）、手动触发一次会被拒绝的 `develop` → `production`、从 `develop` 创建并推送 `release`、手动触发一次会被拒绝的 `release` → `test`。
- 没有登录服务器，没有修改服务器配置或 GitHub Environments。

## 过程中的问题

- 第一次推送 `d203157` 的 CI（运行 47286965797）失败，自动部署**被跳过**（`test-deploy-gate`、`deploy-test` 均为 skipped），符合 AC-11。失败原因：
  1. shellcheck SC2016：`scripts/tests/workflow-config.test.sh` 新增的一项检查缺少 `# shellcheck disable=SC2016`（本机没有 shellcheck，提交前未发现）。已在 `b264e2e` 补上。
  2. 后端 `tests/integration/test_review_fixes.py::test_password_check_does_not_block_event_loop` 计时断言超限（0.51 秒 > 0.3 秒）。本变更未改后端；下一次运行通过，属于偶发失败，未处理。
- 第一次推送 `release`（`d203157`，CI 运行 47287127731）同样因 shellcheck 失败；`test-deploy-gate`、`deploy-test` 跳过，没有部署。之后把 `release` 快进到 `b264e2e` 重跑。

## 验收

| AC | 证据 | 结果 |
|----|------|------|
| AC-FR-PLAT-005-10 develop 通过 CI 后自动部署 test | CI 运行 47288163754（push，`b264e2e`）：backend、frontend、contract、scripts、stack 全部 success → `test-deploy-gate` success → `deploy-test / deploy` success（分支检查通过；"CI must have passed" 按设计跳过；构建、复制、迁移重启、三站健康检查、5432 公网不可达均 success）。之后 `https://dev-saiflow-{app,admin,line}.aibaba.asia/api/v1/health` 均返回 `{"status":"ok","version":"b264e2ef13acfca1de4d5db0ecb2b17708d4a89a","database":"ok"}` | 通过 |
| AC-FR-PLAT-005-11 CI 未通过不部署 | CI 运行 47286965797（push，`d203157`）：backend、scripts failure → `test-deploy-gate`、`deploy-test` skipped，TEST 未更新；`scripts/tests/ci-config.test.sh` 检查 gate `needs` 全部 5 个 job | 通过 |
| AC-FR-PLAT-005-12 不部署过时提交 | `scripts/tests/is-branch-head.test.sh`（11 项，含"已不是最新提交 → current=false、退出 0"与"查询失败 → 退出 2"）；`ci-config.test.sh` 检查 `deploy-test` 只在 `current == 'true'` 时运行；运行 47288163754 中 gate 输出 current=true 后才部署 | 通过（脚本测试 + CI 配置） |
| AC-FR-PLAT-005-13 手动部署按目标限制分支 | Deploy 运行 47287011591（dispatch，`develop` → `production`）：分支检查步骤 failure，日志 `deploy refused: 'refs/heads/develop' cannot be deployed to 'production'`，后续构建、SSH、部署步骤全部 skipped。Deploy 运行 47287172213（dispatch，`release` → `test`）：`deploy refused: 'refs/heads/release' cannot be deployed to 'test'`，同样未构建。`release` → `production` 被接受、其他组合被拒由 `scripts/tests/require-deploy-branch.test.sh`（11 项）覆盖 | 通过 |
| AC-FR-PLAT-005-14 推送 release 只运行 CI | CI 运行 47290149792（push `release`，`b264e2e`）：五个 CI job 全部 success，`test-deploy-gate` 与 `deploy-test` skipped；推送 `release` 前后 Deploy 工作流只有上面两次手动触发的运行，没有由推送产生的部署 | 通过 |
| AC-FR-PLAT-005-01 推送不触发部署（其他分支 / PR） | `workflow-config.test.sh`：Deploy 的触发只有 `workflow_dispatch` 与 `workflow_call`；`ci-config.test.sh`：gate 只在 push 到 `develop` 时运行，CI 中只有一个 job 调用 Deploy，且不出现 production | 通过（配置测试） |

## 测试

- 本机：`scripts/tests/*.test.sh` 全部通过（含新增 `require-deploy-branch.test.sh`、`is-branch-head.test.sh`、`ci-config.test.sh` 与修改后的 `workflow-config.test.sh`）。
- CI：运行 47288163754 的 shellcheck 与 script tests 通过。
