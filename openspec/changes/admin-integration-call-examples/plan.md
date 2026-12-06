# 后台 ID 展示与调用示例 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 展示组织租户 ID 和应用内部 ID，并让平台管理员按真实授权对生成、复制当前应用调用示例。

**Architecture:** 复用现有组织列表与应用管理接口，不改后端、数据模型、查询协议或生成客户端。列表增加独立 ID 列；应用页按内部 ID 打开独立示例弹窗，每次挂载读取当前应用详情，授权对整体选择，文本在内存中生成。

**Tech Stack:** React 18、TypeScript、Ant Design、TanStack Query、Vitest、Testing Library、pnpm；交付沿用 develop 与 GitHub Actions。

**Spec:** [组织管理 delta](specs/web-admin/spec.md)、[接入应用 delta](specs/result-sync/spec.md)；安全与协议依赖 [sync-query-api delta](../sync-query-api/specs/result-sync/spec.md) 的 FR-ENTRY-018/021/023/027。

## Global Constraints

- 组织展示真实 `tenant_id` 和现有 `member_count`（包括 0），不改变成员统计、名称搜索、详情跳转和每页 50 条分页。
- 内部 `id` 独立展示，不替代 Header 的 `appid`；既有编辑、轮换、启停、调用记录保持可达。
- 示例为 `POST /api/integration/v1/query`，Header 含 `Content-Type: application/json`、当前 `appid` 和 `appSecret`；正文仅含所选授权的字符串 `ruleCode`/`tenantId` 与整数 `page=1`、`pageSize=100`。
- 默认不传时间，不自动查询，不修改授权、同步规则或目标行，不推导 tenantId，不组合未授权的租户与规则。
- 真实凭据只在授权 admin 页面内存及用户主动复制的剪贴板中使用；不存入 localStorage/sessionStorage、日志、截图或测试样本。通用规则文档继续使用凭据占位值。
- 沿用 STD-006、STD-008 和中文/英文；不新增依赖、迁移、管理接口或部署配置。
- 只在 develop 上推进，保留已有无关改动；临时日志、截图和浏览器受控样本仅放 `temp/`。不创建 design.md/tasks.md，不归档、不部署生产。
- 按 AI-WORKFLOW.md §2，实施前确认本方案；提交与推送仅限本次需求、代码、测试及验证证据。

## Review Focus

- 密钥已轮换但列表仍旧：重新打开必须重新读取详情；Task 3 测试旧列表与新详情、关闭重开。
- 同一规则授权多个租户：按 `(tenant_id, rule_id)` 标识选项；Task 3 测试三组合法授权与不可生成的第四组。
- A 详情延迟返回而用户已切换 B：组件按应用 ID 卸载/重建，查询键分离；Task 3 测试迟到结果不能覆盖 B。
- 当前应用详情失败或尚未返回：不显示旧缓存请求，不能复制；Task 3 测试等待、失败、手动重试、空授权。
- 超长密钥、授权名、窄屏及语言切换：文本可换行且可选择，操作可达；Task 3 增加中文及特殊字符渲染测试，Task 4 做真实浏览器检查。

## 执行状态（2026-12-06）

Tasks 1–3 已完成 RED/GREEN；相关回归 43/43、全量前端 1227/1227、lint/build 与规格校验通过。Task 4 浏览器 DOM 交互已检查，但可见窗口/截图不可用；独立审查代理禁用，已单独自审。TEST 发布尚待本次提交的 Actions，详细证据见 [verification.md](verification.md)。

## Task 1: 组织租户 ID 列（FR-SYS-064，AC-04/05）

**Files:** 修改 `apps/web-admin/src/pages/OrganizationsPage.tsx`；测试 `apps/web-admin/src/pages/organizations.test.tsx`。

**Interfaces:** 消费已有 `Organization.tenant_id/member_count` 与 `sync.tenantId` 中英文标题；不产生新 API 或共享接口。

- [ ] 1. 新增失败测试：组织 9/成员 3、组织 12/成员 0，各行精确显示对应 ID 和人数；中英文列标题、过滤清除、51 条数据翻页与真实租户详情链接保持正确，既有 AC-01..03 测试保留。
  核心用例名 `shows real tenant IDs and zero members (064-04)`，沿用 `org()`、`signedIn()` 和 `renderAt()`；行断言示例：
  ```tsx
  expect(screen.getByRole("columnheader", { name: "租户 ID" })).toBeInTheDocument();
  expect(within(rowA).getAllByRole("cell")[0]).toHaveTextContent(/^9$/);
  expect(within(rowA).getAllByRole("cell")[4]).toHaveTextContent(/^3$/);
  expect(within(rowB).getAllByRole("cell")[0]).toHaveTextContent(/^12$/);
  expect(within(rowB).getAllByRole("cell")[4]).toHaveTextContent(/^0$/);
  ```
- [ ] 2. Run: `pnpm --filter @saiflow/web-admin test src/pages/organizations.test.tsx`。Expected: 新测试因缺少租户 ID 列失败，既有用例不被改写为错误预期。
- [ ] 3. 在组织列定义首部增加 `title: t("sync.tenantId")`、`dataIndex: "tenant_id"`，保留现有成员列、rowKey、搜索和分页。
- [ ] 4. 重跑同一命令。Expected: 全部通过，记录 RED/GREEN 输出到本 change 的 verification.md。

## Task 2: 接入应用内部 ID 列（FR-ENTRY-028，AC-01）

**Files:** 修改 `apps/web-admin/src/pages/sync/IntegrationAppsPage.tsx`、`apps/web-admin/src/i18n/integration.en.ts`、`apps/web-admin/src/i18n/integration.zh.ts`；测试 `apps/web-admin/src/pages/sync/integration-apps.test.tsx`。

**Interfaces:** 消费已有 `IntegrationApp.id/appid`，新文案键 `integration.internalId`（Internal ID / 内部 ID）。

- [ ] 1. 新增失败测试：应用内部 ID 2 在独立单元格展示，appid 与密钥完整可见；中文和英文标题正确，现有编辑、轮换、状态与日志链接仍对应应用 2。
  核心用例名 `shows internal ID separately from authentication appid (028-01)`，沿用现有 `setup()` 的应用 2：
  ```tsx
  expect(screen.getByRole("columnheader", { name: "Internal ID" })).toBeInTheDocument();
  expect(within(row).getAllByRole("cell")[0]).toHaveTextContent(/^2$/);
  expect(row).toHaveTextContent("app_erp_complete");
  expect(within(row).getByRole("link", { name: "Call logs" })).toHaveAttribute("href", "/sync/monitor?appId=2");
  ```
- [ ] 2. Run: `pnpm --filter @saiflow/web-admin test src/pages/sync/integration-apps.test.tsx`。Expected: 新测试因缺少 ID 列失败。
- [ ] 3. 增加 `dataIndex: "id"` 的独立列与两份语言文案，不改凭据列、rowKey 和操作身份；为新增操作保留横向滚动空间。
- [ ] 4. 重跑同一命令。Expected: 新旧应用测试全部通过。

## Task 3: 调用示例弹窗（FR-ENTRY-029，AC-01..05）

**Files:** 新增 `apps/web-admin/src/pages/sync/IntegrationCallExampleDialog.tsx`；修改应用页、两份 integration 语言资源及 `apps/web-admin/src/services/integration.ts`；扩展现有 `integration-apps.test.tsx`。

**Interfaces:** 新组件 `IntegrationCallExampleDialog({ appId, onClose }: IntegrationCallExampleDialogProps)`，props interface 包含 `appId: number` 和 `onClose: () => void`；应用页仅保存正在展示的内部 ID。服务新增 `integrationKeys.app(id: number)` 查询键，继续调用已有 `integrationApi.getApp(id)`，不新增 endpoint。

- [ ] 1. 先添加失败测试：单授权完整请求与复制；三组授权 `(9,7)`、`(12,7)`、`(12,8)` 的整体选择与正文变更；无授权、挂起、503/重试；关闭重开读取轮换后的密钥；不同应用切换及迟到响应；中文文案、特殊字符作为文本显示；剪贴板成功/失败反馈。断言所有示例交互只读取当前应用详情，不调用查询或写接口，密钥和示例不进入持久存储。
  核心用例名 `generates and copies a current app request without querying (029-01/04)`，沿用应用 fixture 及 `setup()`：
  ```tsx
  const example = within(dialog).getByText(/^POST \/api\/integration\/v1\/query/).textContent!;
  expect(example).toContain("appid: app_erp_complete\nappSecret: full-secret-not-masked");
  expect(JSON.parse(example.split("\n\n")[1]!)).toEqual({ ruleCode: "R_ABCDEFGH", tenantId: "9", page: 1, pageSize: 100 });
  expect(api.count("POST /api/integration/v1/query")).toBe(0);
  expectNoStoredSecret();
  ```
  其他用例分别命名为 `switches only complete grant pairs`、`reopens with the latest secret`、`ignores another app's late detail`、`shows pending, empty and retry states`、`reports clipboard failure`，逐一断言所列行为，不只断言 mock 被调用。
- [ ] 2. Run: `pnpm --filter @saiflow/web-admin test src/pages/sync/integration-apps.test.tsx`。Expected: 新测试因无“调用示例”按钮/弹窗失败。
- [ ] 3. 应用页增加 `integration.callExample` 按钮，按 ID 挂载弹窗。弹窗以 ID 分离查询键，`staleTime: 0`、`gcTime: 0`、`retry: false`；等待/重新读取期间隐藏请求文本，失败显示 ErrorText 与 `common.retry` 手动重试按钮，不取列表凭据作为兜底。
- [ ] 4. 成功详情以 `${tenant_id}:${rule_id}` 为选项值，选项文本包含租户名称、租户 ID、规则名和 ruleCode；默认首个有效授权，切换整体授权对。请求用 `JSON.stringify(..., null, 2)` 格式化正文，以 React 文本节点显示在可换行 pre 中，不使用 HTML 注入。无授权显示配置说明，不生成或复制占位请求。
- [ ] 5. 复用 clipboard 成功/失败反馈；增加警示“含当前密钥，请勿公开分享；仅生成文本，不执行查询”。不创建在线调试、时间编辑器、SDK 或下载按钮。
- [ ] 6. Run: `pnpm --filter @saiflow/web-admin test src/pages/sync/integration-apps.test.tsx src/pages/sync/api-detail.test.tsx src/pages/organizations.test.tsx`。Expected: 新用例及通用规则占位文档回归全部通过；先失败再通过的证据逐项记录。

## Task 4: 全量验证、审查与 TEST 交付

**Files:** 新增 `openspec/changes/admin-integration-call-examples/verification.md`；临时输出仅 `temp/admin-integration-call-examples-*`。

**Interfaces:** 消费 Tasks 1–3 的实际代码和测试；产出 FR/AC→测试→结果、未覆盖边界、交付 SHA 与 Actions/健康证据。

- [ ] 1. Run: `pnpm --filter @saiflow/web-admin lint`、`pnpm --filter @saiflow/web-admin build`、`pnpm -r test`。Expected: 全部通过；任何已有失败按名称报告，不隐瞒或改动无关模块以通过。
- [ ] 2. Run: `pnpm --filter @saiflow/web-admin dev --host 127.0.0.1`。在浏览器使用受控合成数据验证组织 ID/人数/搜索、应用 ID、授权切换、请求格式、复制、关闭重开、加载/空/失败、中文/英文及窄屏；检查控制台和网络无查询/写入。截图只含合成凭据，标明这是本地 UI 验证，不能替代真实 TEST 业务验收。
- [ ] 3. 使用 requesting-code-review 做最终审查；审查工具拒绝时不换入口绕过，明确报告独立审查未完成。所有实际发现先复现为失败测试再修复，并重跑相关测试和全量验证。
- [ ] 4. 提交前复核 `git status`、完整待提交 diff、最近提交风格及秘密扫描；仅暂存本 change 的提案/规格/方案/验证记录、相关前端代码和测试。现有部署脚本、sync-query-api 验证记录及两份未跟踪产品文档不混入本次提交。
- [ ] 5. 获本次提交/推送授权后创建新提交（引用 FR-SYS-064、FR-ENTRY-028/029），推送 develop；不 amend、不跳钩、不 force push。若远端已前移，先核对差异，不能覆盖他人提交。
- [ ] 6. 等待该确切 SHA 的 CI 后端、前端、契约、脚本、stack 全通过，沿用自动 deploy-test；失败停止并报告，不改为手动绕过。部署保留既有备份、恢复验证和健康检查流程。
- [ ] 7. 核对 Actions TEST 发布成功，三站首页返回 HTML、`/api/v1/health` 返回 `status=ok`、`database=ok` 且 `version` 为同一 SHA（沿用 scripts/smoke-check.sh）；检查管理入口与两个查询副本健康，不以健康通过宣称管理员功能已验收。实际域名从仓库配置/TEST 环境现值取得，不猜测。
- [ ] 8. 更新 verification.md，提供 TEST 入口、确切版本及用户验收点；不自动发布生产，不归档前置未归档的 result-sync 变更。

## 确认点与覆盖核对

- 实施前：确认三项任务、无后端/模型/接口变化，以及仅本次文件的提交/推送；TEST 已由本轮请求授权。
- 普通实现细节、TDD 循环及已授权的 Actions 流程连续执行，不反复询问是否继续；只在新范围、权限拒绝、不可逆操作或实际阻碍时停止。
- 覆盖：FR-SYS-064 AC-01..03 为既有回归，AC-04/05→Task 1；FR-ENTRY-028 AC-01→Task 2；FR-ENTRY-029 AC-01..05→Task 3；凭据安全后端契约由已有测试和 Actions 校验，真实 TEST 登录后功能验收→Task 4/用户。
