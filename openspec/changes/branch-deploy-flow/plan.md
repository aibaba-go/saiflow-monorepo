# branch-deploy-flow Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 推送到 `develop` 且 CI 通过后自动部署测试环境；手动部署按目标限制分支（test←`develop`，production←`release`）；推送到 `release` 只跑 CI。

**Architecture:** 自动部署做成 CI 工作流的最后一个 job：它 `needs` 全部 CI job，再以可复用工作流（`workflow_call`）调用现有 `deploy.yml`，目标写死为 `test`。这样不依赖默认分支 `main` 上的工作流文件（`workflow_run` 会依赖），CI 通过也由 `needs` 保证。调用前用一个 gate job 检查该提交是否仍是 `develop` 最新提交（AC-12）。

**Tech Stack:** GitHub Actions、bash 脚本 + `scripts/tests/*.test.sh`（`lib.sh` 的 `check`/`finish`）、`gh` CLI。

**Spec:** `openspec/changes/branch-deploy-flow/specs/platform-baseline/spec.md`（FR-PLAT-005，AC-01～14）；`proposal.md` 的 Open questions 已由负责人按默认假设确认（2026-12-04）。

## Global Constraints

- 测试环境部署只接受 `refs/heads/develop`；生产部署只接受 `refs/heads/release`；其余一律拒绝，且在构建前拒绝（AC-13）。
- 自动部署的目标只能是 `test`，工作流里不得出现自动部署到 `production` 的路径（AC-10）。
- 自动部署只在 `push` 到 `develop` 时发生；`release`、其他分支、PR 都不部署（AC-01、AC-14）。
- 手动部署仍然先检查 CI 已通过（AC-02）；默认目标仍为 `test`（AC-08）；镜像标签与 Environment 仍按目标隔离（AC-07）。
- 部署步骤本身（构建、备份、迁移、Compose 更新、健康检查）不改。
- 测试回滚靠在 `develop` 上回退；不支持手动指定旧提交（Open question 2）。

## Review Focus

1. CI 的并发设置：`develop` 上新的推送不得取消正在部署的 CI 运行（部署中途被取消可能停在迁移中间）；其他分支仍取消旧运行。→ Task 3 的静态测试检查 `cancel-in-progress` 对 `develop` 为 false。
2. 被调用的 `deploy.yml` 里 `github.event_name` 是调用方的 `push`：CI 通过检查只能在这种情况下跳过，手动触发（`workflow_dispatch`）时必须照常执行。→ Task 3 测试该条件。
3. 可复用工作流的部署并发：`deploy-<environment>` 必须在 job 级别，手动与自动部署测试环境时互相排队。→ Task 3 测试。
4. gate 判断"仍是最新提交"时 API 失败：应视为"不部署"并让 CI 运行失败可见，而不是静默跳过或照常部署。→ Task 2 测试退出码 2。
5. `release` 推送触发了 CI，但 `deploy-test` 的条件必须同时要求 `push` 与 `refs/heads/develop`。→ Task 3 测试。

---

### Task 1：部署分支按目标环境检查（AC-13）

**Files:** Modify `scripts/require-deploy-branch.sh`、`scripts/tests/require-deploy-branch.test.sh`、`.github/workflows/deploy.yml`（分支检查步骤）、`scripts/tests/workflow-config.test.sh`（"first gate" 一条）

**Interfaces:** Produces `require-deploy-branch.sh <environment> <git ref>`：`test` + `refs/heads/develop` → 0；`production` + `refs/heads/release` → 0；其余（含未知环境、空参数）→ 1，stderr 写 `deploy refused: '<ref>' cannot be deployed to '<environment>'`。

- [x] **Step 1：改测试。** 用例：`test refs/heads/develop`→0；`production refs/heads/release`→0；`test refs/heads/release`→1；`production refs/heads/develop`→1；`test refs/heads/chore/ai-workflow-v2`→1；`test refs/tags/develop`→1；`production refs/heads/release-old`→1；`staging refs/heads/develop`→1；无参数→1；拒绝信息同时含 ref 与环境名。
- [x] **Step 2：** `bash scripts/tests/require-deploy-branch.test.sh` → 预期 FAIL。
- [x] **Step 3：** 改脚本；`deploy.yml` 步骤名改为 `only develop (test) or release (production) may be deployed`，命令 `bash scripts/require-deploy-branch.sh "${{ inputs.environment }}" "$GITHUB_REF"`；`workflow-config` 的 "first gate" 检查改为匹配这条命令。
- [x] **Step 4：** 两个测试 → PASS。
- [x] **Step 5：提交** `[branch-deploy-flow] check the deploy branch per target: develop for test, release for production (FR-PLAT-005)`

### Task 2：判断提交是否仍是分支最新提交（AC-12）

**Files:** Create `scripts/is-branch-head.sh`（100755）、`scripts/tests/is-branch-head.test.sh`（100755，按 `require-ci-success.test.sh` 的方式造假 `gh`）

**Interfaces:** Produces `is-branch-head.sh <sha> <branch>`：用 `gh api "repos/$GITHUB_REPOSITORY/commits/<branch>" --jq .sha` 取分支最新提交；相等 → 退出 0 并输出 `current=true`；不等 → 退出 0 并输出 `current=false`，stderr 说明 `<sha> is no longer the head of <branch> (<head>)`；`gh` 失败或结果为空 → 退出 2。输出格式可直接追加到 `$GITHUB_OUTPUT`。

- [x] **Step 1：写测试。** 假 `gh` 返回同一 sha → `current=true`、0；返回别的 sha → `current=false`、0、stderr 含两个 sha；假 `gh` 退出 1 → 2；返回空 → 2；缺参数 → 2。
- [x] **Step 2：** 运行 → FAIL（脚本不存在）。
- [x] **Step 3：** 写脚本。
- [x] **Step 4：** 运行 → PASS；`git ls-files -s` 确认两个文件为 100755（`executable-bits` 测试会查）。
- [x] **Step 5：提交** `[branch-deploy-flow] add the check that a commit is still the head of its branch (FR-PLAT-005)`

### Task 3：CI 在 develop 通过后自动部署测试环境（AC-01、02、07、08、10、11、14）

**Files:** Modify `.github/workflows/ci.yml`、`.github/workflows/deploy.yml`、`scripts/tests/workflow-config.test.sh`；新增 `scripts/tests/ci-config.test.sh`（100755，静态检查 `ci.yml`）；文档 `docs/30-design/adr/ADR-008-vps-docker-hosting.md`（"部署"一行，版本 +0.1）、`docs/deployment/README.md` §3（版本 +0.1）、`docs/30-design/adr/ADR-006-ai-native-workflow.md`（发布分支一节加注，1.2.12）

**Interfaces:** Consumes Task 1 的 `require-deploy-branch.sh`、Task 2 的 `is-branch-head.sh`。

**ci.yml：**
- `on.push.branches: [develop, release]`；首行注释改为"CI 在推送到 develop、release 和所有 PR 时运行；develop 上全部通过后自动部署测试环境（FR-PLAT-005）"。
- `concurrency.cancel-in-progress: ${{ github.ref != 'refs/heads/develop' }}`。
- 新 job `test-deploy-gate`：`if: github.event_name == 'push' && github.ref == 'refs/heads/develop'`，`needs: [backend, frontend, contract, scripts, stack]`，checkout 后运行 `bash scripts/is-branch-head.sh "$GITHUB_SHA" develop >>"$GITHUB_OUTPUT"`（`GH_TOKEN: ${{ github.token }}`，权限 `contents: read`），输出 `current`。
- 新 job `deploy-test`：`needs: [test-deploy-gate]`，`if: needs.test-deploy-gate.outputs.current == 'true'`，`uses: ./.github/workflows/deploy.yml`，`with: { environment: test }`，`secrets: inherit`，job 级 `permissions: { contents: read, packages: write, actions: read }`。

**deploy.yml：**
- `on` 增加 `workflow_call`，输入 `environment`（`type: string`，`required: true`）；`workflow_dispatch` 不变（默认 test，选项 test/production）。首行注释改为说明两种触发方式。
- 工作流级 `concurrency` 移到 `deploy` job 级（`group: deploy-${{ inputs.environment }}`，`cancel-in-progress: false`）。
- CI 通过检查步骤加 `if: github.event_name != 'push'`，并注释：只有 CI 在 `needs` 全部通过后调用时 event 才是 `push`。

- [x] **Step 1：写测试。** `ci-config.test.sh`：push 分支恰为 `[develop, release]`；`cancel-in-progress` 为上面的表达式；`deploy-test` 存在且 `uses: ./.github/workflows/deploy.yml`、`environment: test`、`secrets: inherit`；gate 的 `if` 同时含 `github.event_name == 'push'` 与 `refs/heads/develop`；gate 的 `needs` 含五个 CI job；`ci.yml` 里不出现 `environment: production`；`deploy-test` 的 `if` 引用 gate 的 `current`。`workflow-config.test.sh`："deploy is manual only" 改为"触发方式恰为 workflow_dispatch 与 workflow_call"（并检查不含 `push:`、`pull_request:`、`workflow_run:`）；并发组在 job 级（6 空格缩进 `concurrency:`）；CI 检查步骤带 `if: github.event_name != 'push'`；`workflow_call` 的 `environment` 输入为 `required: true`。
- [x] **Step 2：** 两个测试 → FAIL。
- [x] **Step 3：** 改两个工作流。
- [x] **Step 4：** 两个测试 → PASS；`python` 用 `yaml.safe_load`（`encoding='utf-8'`）解析两个工作流不报错；全部 `scripts/tests/*.test.sh` 通过。
- [x] **Step 5：** 改三份文档：ADR-008"部署"一行写明三种方式（develop 自动→test；手动 test←develop；手动 production←release），README §3 写清"合并到 develop 即自动部署测试；发布生产：把 develop 合并到 release，CI 通过后手动部署 production"及回滚方式；ADR-006 加注。各文档更新版本与修订记录。
- [x] **Step 6：提交** `[branch-deploy-flow] auto-deploy develop to TEST after CI and accept release only for production (FR-PLAT-005)`

### Task 4：TEST 发布、创建 release 与验收（需要负责人授权）

- [x] **Step 1：** 推送 `develop`。预期：CI 全部通过后 `test-deploy-gate` 输出 `current=true`，`deploy-test` 自动部署成功，测试环境 `/api/v1/health` 的 `version` 等于该提交（AC-10）。
- [x] **Step 2：** Actions 手动触发 Deploy：分支 `develop`、目标 `production` → 预期在分支检查步骤被拒绝，未构建（AC-13）。
- [x] **Step 3：** 从 `develop` 创建并推送 `release`。预期：CI 运行，`test-deploy-gate` 与 `deploy-test` 被跳过，没有部署（AC-14）；再手动触发分支 `release`、目标 `test` → 在分支检查步骤被拒绝（AC-13）。
- [x] **Step 4：** 写 `verification.md`（AC → 证据 → 结果；AC-11、AC-12 以脚本测试与 CI 运行记录为证据）并提交。

## 需要负责人确认的检查点

1. **自动部署挂在 CI 里，而不是用 `workflow_run`。** `workflow_run` 只读默认分支 `main` 上的工作流文件，每次改部署流程都得同步 `main`；挂在 CI 末尾可以直接用 `develop` 上的文件。代价：CI 的运行记录里会多一个部署 job，CI 的权限声明里也会出现部署用的权限（只在该 job 上）。
2. **Task 4 Step 2 会对生产触发一次"会被拒绝的"部署。** 分支检查是第一步，被拒绝时不会构建、不登录服务器；但这个 job 会拿到 production Environment 的变量和 Secrets。如果你不希望这样，可以只靠 Task 1 的脚本测试作为证据，跳过这一步。
3. **生产首次从 `release` 部署不在本变更内。** 本变更只验证 `release` 能被生产接受（脚本测试）和推送 `release` 不部署；真正发布生产时另行授权。
