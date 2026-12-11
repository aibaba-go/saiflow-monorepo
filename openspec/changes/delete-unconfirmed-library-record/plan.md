# 单据库删除未确认记录 Implementation Plan

> **For agentic workers:** Use `executing-plans` and `test-driven-development` in the main session.

**Goal:** 只让有权限的注册用户从单据库移除从未成功提交确认的待核验记录，保留原件与既有用量。

**Architecture:** 在现有 `ocr_jobs` 行新增可空移除时间，保持外键、原始载荷和任务占用关系；客户任务查询及首页任务视图排除已移除行。删除和确认共用任务行锁；用已有不可变确认审计识别曾提交、后被清除结果的任务，不新增重复历史字段。Web 使用后端返回的状态资格配合现有核验权限控制入口，服务端始终重新校验。

**Tech Stack:** FastAPI、SQLAlchemy async、PostgreSQL / Alembic、生成式 OpenAPI 客户端、React Query、Ant Design、pytest / Vitest。

**Spec:** [FR-OCR-017 / AC-06–09](specs/recognition/spec.md)、[FR-SYS-130 / AC-04–06](specs/web-pc/spec.md)；NFR-SEC-003/004/005/010、NFR-USAB-003/004。

## Global Constraints

- 不新增权限；跨租户或不可见 404、可见但无核验权限 403、状态已变 409。仅单条删除，不提供恢复或 LINE Mini 入口。
- 不删除任务/原件/结果物理数据、不归还扫描用量、不重新入待处理、不产生同步或撤销事件。既有“删除结果”接口保持行为。
- API 只能通过后端 OpenAPI 生成契约；Python 命令在 `services/api/` 内执行。并发测试用受保护的本地/CI 临时 PostgreSQL，不能对部署数据库运行 pytest。

## Review Focus

- 已确认或退回后再“删除结果”，审计历史仍使任务不可删除（任务 1）。
- 删除先成功时，旧详情、保存/确认、重复删除和防重复键重放不能读回或复活；原件仍占用且用量不变（任务 1）。
- 真实 PostgreSQL 两个事务依次争同一行，确认/删除两种获胜顺序都要可重复验证（任务 1）。
- 服务端拒绝后行仍应留在相应列表；租户切换不能操作旧弹窗或污染新租户缓存（任务 2）。
- 删除筛选后的末页最后一行，页码回到有效页但保持筛选；快速提交不重复发请求（任务 2）。

---

### Task 1: 持久化移除、授权和并发（FR-OCR-017）

**Files:** `services/api/app/{models/document.py,schemas/job.py,routers/ocr_jobs.py,services/job_service.py,services/review_service.py,services/upload_service.py}`；新增 `services/api/alembic/versions/0027_remove_unconfirmed_ocr_job.py`；扩展 `services/api/tests/integration/{test_ocr_jobs,test_review_confirm,test_dashboard,test_migrations}.py`；更新数据模型条目并生成 API 资产。

**Interfaces:** `DELETE /api/v1/ocr/jobs/{job_id}` (`deleteUnconfirmedOcrJob`)，成功 204；不符合状态时 409 `job_state_changed`；`JobOut.library_delete_eligible: bool = False` 只描述状态是否符合，权限由服务端重新检查。`job_service.delete_unconfirmed(db, ctx, principal, job_id) -> None` 不提交，由路由 commit。

- [x] **RED：** `test_delete_unconfirmed_keeps_file_usage_and_audit` 断言 204、普通/待核验列表和首页 recent/count 无该任务，任务/结果访问和旧幂等键重放 404，另用同原件建立仍 409 `file_in_use`，原件元数据/对象、识别载荷和额度预占不变；仅新增 `job.delete_unconfirmed` 审计，无同步事件。`test_delete_unconfirmed_respects_visibility_and_verify_permissions` 覆盖同租户无浏览 404、跨租户 404、仅浏览/游客 403、自有核验与核验他人允许。`test_delete_unconfirmed_rejects_ineligible_state` 覆盖待复核、已确认、退回、匹配中、识别中、识别失败，以及成功确认→删除结果后的任务；断言 409 且状态、结果与记录不被此接口改变。迁移测试核对 `0026` → `0027`、视图仍按原列/权限导出且排除移除行、数据保持，未使用删除时可降级。
- [x] **RED（并发）：** `test_delete_unconfirmed_serializes_with_confirmation` 用独立会话及异步屏障在任务行锁处固定赢家，分别覆盖先确认→确认 200、删除 409；先删除→删除 204、确认 404；断言没有业务确认/移除双成功、没有额外复核/同步。保留 `test_delete_results_keeps_raw` 原断言。运行 `REQUIRE_INTEGRATION=1 uv run pytest tests/integration/test_ocr_jobs.py tests/integration/test_review_confirm.py tests/integration/test_dashboard.py tests/integration/test_migrations.py -q`，先见新端点/迁移不存在导致预期失败。
- [x] **GREEN（存储）：** `0027` 添加 `OcrJob.library_removed_at`（可空、无默认回填），为 `audit_log.target_id` 加仅匹配 `target_type='ocr_job' AND action='result.confirm' AND result='success'` 的部分索引；保留现有 `reporting.jobs` 列、排序语义与权限，用 `CREATE OR REPLACE VIEW` 增加未移除过滤。降级先检查是否已有标记：无标记才还原视图、索引与列，避免把已移除记录恢复到客户系统。更新 `DM-OcrJob` 生命周期，不在产品文档重复列级结构。
- [x] **GREEN（API）：** 在 `job_access` 的共同条件和 `_visible` 列表/回放范围排除移除行；复核的独立按 ID 写入口也排除。原件接口保留上传者既有访问权；非上传者不能只凭已移除任务获得访问。保留原件已被任务占用的判定（待处理列表和上传删除都仍看到该关联）。接入既有 CSRF/上下文，行锁拿到后校验注册身份、`require_edit`、`VERIFYING` 且无已提交证据（当前确认标记、退回复核历史或成功 `result.confirm` 审计）；在同一事务记录移除和审计，不调用同步、额度或对象存储。列表对候选项批量查审核历史和确认审计，不为每行单独查。运行 `pnpm generate:api-client` 更新 `docs/30-design/openapi.json` 及 `packages/api-client/src/generated/schema.ts`。
- [x] 重跑针对用例；`uv run ruff check .`、`uv run ruff format --check .`、真实 PostgreSQL 后端全套通过；如果本机无可用数据库，明确记录本地未验证并用 CI 强制真实 PostgreSQL 门禁，不能把 skipped 当作通过。

### Task 2: 单据库删除入口和状态刷新（FR-SYS-130）

**Files:** `apps/web-pc/src/pages/{LibraryPage,ocr-library.test}.tsx`、`apps/web-pc/src/ocr/{JobTable.tsx,api.ts}`、`apps/web-pc/src/i18n/{en,th,zh}.ts`。

**Interfaces:** `deleteUnconfirmedJob(jobId: string)` 用生成客户端；`JobTable` 接收仅由单据库传入的 `onDelete?: (job: JobOut) => void`。使用 `library_delete_eligible` + `canEditJob`，无登录用户信息或无法核验时不渲染入口。

- [x] **RED：** `confirms a named library deletion and refreshes to-verify` 断言取消无请求，确认框含原件名和保留说明；挂起请求不能再次提交；成功提示并更新单据库与待核验缓存；删除按钮不触发行导航。`offers deletion only on eligible editable jobs` 覆盖资格/权限组合并保证 Home 的共用表无入口。`refreshes a stale confirmed row without deleting it` 模拟 409，断言本地化提示且记录刷新为新阶段；补普通失败不误报成功、末页回退、切换租户不误删新租户以及三语键。执行 `pnpm --filter @saiflow/web-pc test src/pages/ocr-library.test.tsx`，先见缺入口失败。
- [x] **GREEN：** 实现受控 Modal 与 `useSubmit`，请求期间锁定确认、取消与关闭。成功走 `App.useApp` 提示，按原租户失效 `jobs`（含待核验和计数）和对应 job/result 缓存；按 `reports/api.ts` 的现有键失效该租户系统首页。以刷新后的 `total` 将空尾页移回有效页，不重置选中的筛选器。409 `job_state_changed` 提示并刷新，其他失败不移除记录，错误按 `errorMessage` 本地化。弹窗随租户切换卸载，旧请求的缓存操作仅限原租户。
- [ ] 重跑目标、Web PC 全套 `test` / `lint` / `build`；启动 Vite，用浏览器验证取消、确认、刷新后的待核验队列、状态冲突、分页及窄屏，并确认首页和 LINE Mini 无新增删除动作。记录 `verification.md` 的 AC→命令、结果与未覆盖项。自动化与取消/成功/冲突/分页/首页浏览器检查已通过；额外队列浏览器对照与原生截图仍未完成，交负责人在 TEST 验收。
- [x] 审查锁顺序、租户隔离、视图和迁移兼容；仅提交该 change 的规格、方案、源码、生成契约、数据模型与验证证据。不纳入自动同步排查或其他已有改动。

## 负责人确认与交付

确认点：采用数据库标记移除但不清理对象；保留已成功确认的审计作为历史判据；扩展一个删除接口及任务摘要资格位。最终经 Actions 对同一 SHA 跑完 CI 后，只部署 TEST。发布保留迁移前备份及恢复检查；一旦发生过删除，不能以直接换回旧镜像或降级 schema 作为默认回滚（旧版本会重新展示记录），优先前向修复；如需恢复备份，另行评估数据边界并获授权。健康检查通过后交负责人做功能验收，不对真实记录代为执行删除，不发布生产或归档合并。
