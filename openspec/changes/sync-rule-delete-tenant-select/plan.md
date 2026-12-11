# 同步规则删除与限定租户选择 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 平台管理员可删除同步规则（连带清理同步库数据、同步记录与版本），并在新建、编辑、复制规则时通过搜索选择限定租户。

**Architecture:** 删除复用现有 PURGE 清理通道：有同步痕迹的规则先置为 `DELETING` 并为每个任务登记 `RECORD_DELETE`/`PURGE`，worker 在该规则最后一个 PURGE 成功后删除剩余记录、版本与规则；没有痕迹的规则直接删除。租户选择复用 `/admin/templates/owners` 搜索与 `OwnerSelect`，规则输出附带 `tenant`（OwnerItem 结构）用于显示名称。

**Tech Stack:** FastAPI、async SQLAlchemy、Alembic、PostgreSQL；React、AntD、React Query、vitest；openapi-typescript 生成的 `@saiflow/api-client`。

**Spec:** `openspec/changes/sync-rule-delete-tenant-select/specs/result-sync/spec.md`（AC-FR-ENTRY-010-12 … -22）；背景 `openspec/changes/result-sync-db/specs/result-sync/spec.md`。

## Global Constraints

- 每个提交映射 FR-ENTRY-010；提交信息格式 `[sync-rule-delete] <说明> (FR-ENTRY-010)`。
- 后端命令在 `services/api/` 内执行：`uv run pytest`、`uv run ruff check .`、`uv run ruff format --check .`。
- 前端：`pnpm -r lint`、`pnpm -r test`；接口变化后运行 `pnpm generate:api-client`，生成物须与后端一致（CI contract 检查）。
- 新错误码 `sync_rule_deleting`（409），前端文案 `err.sync_rule_deleting` 中英文都要有（i18n 测试要求键一致）。
- 删除不触碰 SaiFlow 的任务与结果；`legacy/` 只读；临时文件只放 `temp/`。
- 只部署 TEST，经 GitHub Actions，用通过 CI 的同一提交。

## Review Focus

1. 删除时规则还有待处理/重试中的写入（RETRYING，`next_attempt_at` 在未来）——不应让删除卡住到重试时间；Task 2 的 `test_delete_with_retrying_write_not_blocked` 固定该行为。
2. 删除中规则的失败记录被“重试”——写入类失败记录不应重新登记写入；Task 2 的 `test_retry_skips_writes_of_deleting_rule` 覆盖。
3. 删除中规则的任务被删除结果——不应为删除中规则登记撤销；Task 2 在 `on_results_deleted` 排除 `DELETING`，由 `test_deleting_rule_not_registered_and_blocks_operations` 一并断言。
4. 重复点击删除（PURGE 仍在处理）——不应重复登记 PURGE；Task 2 的 `test_delete_again_skips_jobs_with_pending_purge` 覆盖。
5. 复制对话框不改租户——须沿用原租户而非清空为全部租户；Task 1 `test_copy_keeps_or_changes_tenant` 与 Task 4 前端测试覆盖。

---

### Task 1: 规则输出租户名称、复制可选租户、编辑可改租户（后端）

**Files:**
- Modify: `services/api/app/schemas/sync.py`（`SyncRuleCopyIn`、`SyncRuleOut`）
- Modify: `services/api/app/services/sync_rule_service.py`（`rule_out`、`copy_rule`）
- Test: `services/api/tests/integration/test_sync_api_rules.py`

**Interfaces:**
- Produces: `SyncRuleOut.tenant: OwnerItem | None`（`app.schemas.template_management.OwnerItem`：`tenant_id, kind, name, email`）；`SyncRuleCopyIn.tenant_id: SyncId | None = None`，字段省略时沿用原规则租户，显式 `null` 表示全部租户。

- [x] **Step 1: 写失败测试**（新增 fixture `org_tenant`：创建 `Tenant(kind="organization")` 与 `Organization(name="Siam Parts")`）
  - `test_rule_out_shows_tenant_name`：tenant_id=org 建规则 → `tenant == {"tenant_id": org.id, "kind": "organization", "name": "Siam Parts", "email": None}`；tenant_id=个人租户 → `tenant["name"] == "PO Owner"`；tenant_id=None → `tenant is None`。列表接口返回同样结构。
  - `test_copy_keeps_or_changes_tenant`：原规则 tenant=个人租户 P；复制 body `{name}` → 新规则 `tenant_id == P`；复制 body `{name, tenant_id: org}` → 新规则 org、原规则仍 P；复制 body `{name, tenant_id: None}` → 新规则 None。
  - `test_edit_tenant_only_affects_new_registrations`（AC-20）：规则 tenant=P，`case.job()` + `run_once` 写入 J；PUT tenant_id=org、revision=1 → version 2；再 `case.job()`（P 的新正式结果）→ 无该规则新事件；`po_header` 中 J 仍在。
- [x] **Step 2: 运行确认失败** `uv run pytest tests/integration/test_sync_api_rules.py -k "tenant" -v` → FAIL（无 `tenant` 字段 / 复制忽略 tenant_id）。
- [x] **Step 3: 实现**：`rule_out` 用 `Tenant` 外连 `Organization`、`User` 查出 kind 与名称（组织取 `Organization.name`，个人取 `User.display_name`、`User.email`）；`copy_rule` 用 `body.model_fields_set` 判断是否提供 `tenant_id`。
- [x] **Step 4: 运行通过**，并跑 `uv run pytest tests/integration/test_sync_api_rules.py -v` → PASS。
- [x] **Step 5: 提交** `[sync-rule-delete] show rule tenant by name and let copy choose the tenant (FR-ENTRY-010)`

### Task 2: 删除规则与删除中状态（后端）

**Files:**
- Create: `services/api/alembic/versions/0028_sync_rule_deleting.py`（重建 `sync_rules_status` 为 `('ACTIVE','PAUSED','DISABLED','DELETING')`）
- Modify: `services/api/app/models/sync.py:54`
- Modify: `services/api/app/schemas/sync.py`（`SyncRuleOut.status` 加 `DELETING`；新增 `SyncRuleDeleteOut{deleted: bool, jobs: int}`）
- Modify: `services/api/app/routers/admin_sync.py`（`DELETE /rules/{id}?revision=`，operation_id `adminSyncDeleteRule`；列表过滤加 `DELETING`）
- Modify: `services/api/app/services/sync_rule_service.py`（`delete_rule`；`update_rule`、`set_status`、`copy_rule` 遇 DELETING 返回 409）
- Modify: `services/api/app/services/sync_event_service.py`（`backfill` 遇 DELETING 409；`retry_events` 跳过删除中规则的非 PURGE 记录）
- Modify: `services/api/app/services/sync_service.py`（`on_results_deleted` 排除 DELETING）
- Modify: `services/api/app/sync/worker.py`（PURGE 成功后 `finish_rule_delete`）
- Test: `services/api/tests/integration/test_sync_api_rule_delete.py`（复用 `test_sync_api_events` 的 `event_case`、`process`）

**Interfaces:**
- Produces: `async def delete_rule(db, id: int, revision: int, admin_id: int) -> dict`（返回 `{"deleted": bool, "jobs": int}`）；`async def finish_rule_delete(db, rule_id: int, *, skip_locked: bool = False) -> bool | None`（既有 sync_service 内；True 为已删除，False 为仍有记录，None 为锁暂不可用）；错误 `AppError(409, "sync_rule_deleting", "error.sync_rule_deleting")`。

- [x] **Step 1: 写失败测试**
  - `test_delete_never_synced_rule_immediately`（AC-13）：暂停规则无事件 → DELETE `?revision=1` 200 `{"deleted": True, "jobs": 0}`；GET 404；该规则 `SyncRuleVersion` 0 行；`audit_log` 中 `sync.rule.delete` 1 条。
  - `test_delete_synced_rule_cascades`（AC-12）：两份任务同步后 `po_header` 2 行 → DELETE 200 `{"deleted": False, "jobs": 2}`，GET 显示 `status == "DELETING"`；`process` 后 `po_header`、`po_lines` 0 行，GET 404，该规则事件与版本 0 行，两任务 `review_status == "CONFIRMED"`。
  - `test_delete_revision_conflict_409`（AC-14）：旧 revision → 409 `sync_revision_conflict`，规则、事件、`po_header` 不变。
  - `test_deleting_rule_not_registered_and_blocks_operations`（AC-15/16）：同步 J 后删除（不处理）；`case.job()` 新正式结果 → 该规则无新事件；PUT、POST status `ACTIVE`、copy、backfill 均 409 `sync_rule_deleting`；`on_results_deleted(J)` 不登记该规则。
  - `test_delete_retry_after_target_failure`（AC-17）：`max_retries` 0，改端口后删除并处理 → PURGE `FAILED`，GET 规则 DELETING 且 `failed_count >= 1`；恢复端口，用当前 revision 再 DELETE → 处理后规则 404、`po_header` 0 行。
  - `test_delete_with_retrying_write_not_blocked`：已同步 J，再插入 J 的 RETRYING 写入（`next_attempt_at` +1 小时）→ 删除后 `process` 一次即删除规则。
  - `test_delete_again_skips_jobs_with_pending_purge`：删除后不处理，再用新 revision DELETE → 该任务 PURGE 事件仍只 1 条。
  - `test_retry_skips_writes_of_deleting_rule`：删除中规则的 FAILED 写入记录调用 `/events/retry` → `retried == 0`。
- [x] **Step 2: 运行确认失败** `uv run pytest tests/integration/test_sync_api_rule_delete.py -v` → FAIL（405 / 无 DELETING）。
- [x] **Step 3: 实现**
  - `delete_rule`：锁规则并核对 revision；按 `delete_events` 的顺序锁该规则全部事件 → 用 SKIP LOCKED 锁涉及任务（事件与 `SyncState` 的 job_id 并集，未锁齐返回 `sync_events_busy` 409）→ 重读事件。无任务：删除版本与规则。有任务：把该规则 PENDING/RETRYING 的非 PURGE 事件 `next_attempt_at` 设为当前时间（不再阻挡 PURGE），状态设 `DELETING`、revision+1，为没有 PENDING/RETRYING PURGE 的任务 `enqueue(..., "RECORD_DELETE", "PURGE")`（tenant_id 取任务）。两种情况都记 `sync.rule.delete` 审计并提交；确认登记查询用规则 KEY SHARE 锁防止并发删除使引用失效。
  - `finish_rule_delete`：在 PURGE 分支删除事件后、提交前调用（仅当规则为 DELETING）；锁规则行，若该规则已无任何 `SyncEvent` 与 `SyncState`，删除版本与规则。worker 调用时启用 `skip_locked=True`；返回 None 时回滚本地事件/状态清理，保留 PURGE 等下一轮幂等重试。
- [x] **Step 4: 运行通过**：新文件 PASS，再跑 `uv run pytest tests/integration -k sync -v` → PASS。
- [x] **Step 5: 提交** `[sync-rule-delete] delete sync rules with sync database cleanup and a deleting state (FR-ENTRY-010)`

### Task 3: 生成接口客户端

**Files:**
- Modify: `docs/30-design/openapi.json`、`packages/api-client/src/generated/schema.ts`（生成）

- [x] **Step 1:** `pnpm generate:api-client`
- [x] **Step 2:** `bash scripts/check-generated-clean.sh ...` 之外，确认 diff 只含 delete 端点、`DELETING`、`tenant`、`SyncRuleCopyIn.tenant_id`、`SyncRuleDeleteOut`。
- [x] **Step 3:** 随 Task 2 提交（生成物与后端接口保持一致；实施差异见 `verification.md` Rulings）。

### Task 4: 前端删除按钮、删除中状态与租户选择

**Files:**
- Create: `apps/web-admin/src/pages/sync/TenantPicker.tsx`
- Modify: `apps/web-admin/src/services/sync.ts`（`deleteRule(id, revision)`）
- Modify: `apps/web-admin/src/pages/sync/SyncRulesPage.tsx`
- Modify: `apps/web-admin/src/pages/sync/RuleWizard.tsx`
- Modify: `apps/web-admin/src/i18n/sync.zh.ts`、`sync.en.ts`
- Test: `apps/web-admin/src/pages/sync/rules.test.tsx`、`wizard.test.tsx`

**Interfaces:**
- Consumes: Task 1/2 的 `SyncRuleOut.tenant`、`status: "DELETING"`、`DELETE /rules/{id}?revision`、`SyncRuleCopyIn.tenant_id`。
- Produces: `TenantPicker({ id, value: TenantChoice, onChange })`，`type TenantChoice = { all: boolean; owner: Owner | null }`；`tenantIdOf(choice): number | null | undefined`（指定但未选返回 `undefined` 表示无效）。

- [x] **Step 1: 写失败测试**
  - rules：列表租户列显示 `Organization · Siam Parts`（mock rule `tenant`），`tenant: null` 显示 `All tenants`。
  - rules：点 “Delete” → 确认 → 请求 `DELETE /rules/7?revision=4`，列表刷新；返回 `deleted: false` 时提示删除中。
  - rules：`status: "DELETING"` 行显示 “Deleting”，只有 “Delete” 按钮（无 Edit/Pause/Copy/Backfill）。
  - rules：复制对话框默认沿用原租户，body `{ name, target_id: 1, tenant_id: 9 }`；切到 “All tenants” → `tenant_id: null`；原 “copy can select another target” 测试的期望 body 增加 `tenant_id: 9`。
  - wizard：编辑已有规则（tenant=personal 9）到保存步骤，显示租户选择且选中 “Specific tenant”；搜 “Siam”（mock `GET /api/v1/admin/templates/owners`）选组织后保存 → body `tenant_id` 为组织 id；选 “All tenants” → `tenant_id: null`；选 “Specific tenant” 未选租户时不发请求并提示。
- [x] **Step 2: 运行确认失败** `pnpm --filter web-admin exec vitest run src/pages/sync/rules.test.tsx src/pages/sync/wizard.test.tsx` → FAIL。
- [x] **Step 3: 实现**：`TenantPicker` 为 Radio（全部租户 / 指定租户）+ `OwnerSelect`；向导删除第 0 步的 `InputNumber`，在保存步骤的表单中放 `TenantPicker`（新建与编辑都可见）；复制对话框加 `TenantPicker`；列表加删除 `ConfirmButton`（danger，确认文案说明会删除同步库中该规则写入的数据、同步记录与版本，任务与结果不受影响）、`DELETING` 标签（橙色“删除中”）与过滤项；新增文案 `sync.deleteRuleAction`、`sync.deleteRuleConfirm`、`sync.ruleDeleting`、`sync.deleting`、`sync.specificTenant`、`sync.tenantRequired`、`err.sync_rule_deleting`。
- [x] **Step 4: 运行通过**：上面两个文件 PASS，再 `pnpm -r lint && pnpm -r test` → PASS。
- [x] **Step 5: 提交** `[sync-rule-delete] add rule delete, deleting status and tenant search to web-admin (FR-ENTRY-010)`

### Task 5: 全量验证、部署 TEST 与验证记录

- [x] **Step 1:** `services/api` 内 `uv run ruff check . && uv run ruff format --check . && uv run pytest` → 全部通过。
- [x] **Step 2:** 推送 `feat/billing-library-followup`，等待 CI 全绿（含 contract）。
- [x] **Step 3:** 用该 SHA 触发 Deploy 工作流到 TEST，确认迁移 0028 执行、健康检查通过。
- [x] **Step 4:** 写 `openspec/changes/sync-rule-delete-tenant-select/verification.md`（命令、结果、CI 与部署运行链接、待用户验收项），单独提交。
