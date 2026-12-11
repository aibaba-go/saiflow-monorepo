# 正式业务数据同步到同步库 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把确认 / 终审通过的模板结构化结果，按平台管理员在 web-admin 配置的规则（字段映射或 SQL + 内置视图），准实时写入一个或多个同步库；业务库只新增 5 张表，确认流程不受同步成败影响。

**Architecture:** 确认事务内写一条 outbox 事件（`sync_events`）并 `pg_notify('saiflow_sync','')`；独立进程 `saiflow-be-sync` 通过 LISTEN + 轮询、`FOR UPDATE SKIP LOCKED` 串行取事件，按任务当前状态对账（WRITE / REVOKE / NONE / PURGE），在同步库一个事务内执行规则的全部步骤。规则配置是纯数据（`config jsonb`），渲染、取值、校验、示例生成都是 `app/sync/` 下的纯函数，执行器与进程只负责连接与事务。

**Tech Stack:** FastAPI、SQLAlchemy 2 async + asyncpg（业务库）、psycopg 3 async（同步库）、sqlglot（SQL 校验）、cryptography AESGCM、Alembic、pytest；React 18 + Ant Design 5 + TanStack Query + vitest（web-admin），`@uiw/react-codemirror` + `@codemirror/lang-sql`（SQL 编辑器）；bash（部署脚本）。

**Spec:** `openspec/changes/result-sync-db/specs/result-sync/spec.md`、`openspec/changes/result-sync-db/specs/platform-baseline/spec.md`、`openspec/changes/result-sync-db/design.md`（D1–D9 与 PO 示例）、`proposal.md`、`tasks.md`。执行者必须同时读 spec 与 design；本计划只补充 spec / design 未定的实现决策。

## Global Constraints

- Python 命令只在 `services/api/` 内执行：`uv run pytest …`、`uv run ruff check .`、`uv run ruff format --check .`；集成测试需要 `TEST_DB_*`（`tests/conftest.py:113`），缺失即 skip，不得把 skip 当通过。
- 前端命令：`pnpm --filter @saiflow/web-admin test|lint|build`；`pnpm --filter @saiflow/api-client generate|lint`。
- 临时文件只放 `./temp/result-sync-db/`；`legacy/` 只读；`.claude/commands/opsx/**`、`.claude/skills/openspec-*` 不手改。
- 业务库只新增：迁移 `0026_result_sync`（`revision="0026"`，`down_revision="0025"`，schema `saiflow_v3`），新增 5 张表，不改现有表与已部署迁移。
- 确认事务内只多：每条匹配规则一条 `INSERT sync_events` + 一次 `SELECT pg_notify('saiflow_sync', '')`。
- 同步库 SQL：标识符一律 `psycopg.sql.Identifier`，值一律绑定参数；用户 SQL 中的参数替换为 `%(pN)s`，其余 `%` 转义为 `%%`。
- 口令不得出现在接口响应、日志、操作日志、`sync_events.last_error`、`sync_targets.last_check` 中；同步进程不注入任何同步库口令（只有 `DATA_SOURCE_KEY`）。
- 加密：AES-GCM，密钥 `DATA_SOURCE_KEY`（`Settings.data_source_key`），同步库附加数据 `sync:target:{id}`；数据源保持 `tenant:{t}/source:{s}`，行为不变。
- 运行设置默认值与范围（spec 原文）：总开关默认开；轮询间隔 1–60 秒默认 5；最大重试 0–20 默认 8；首次重试间隔 5–600 秒默认 10；最大重试间隔 60–86400 秒默认 7200；单条同步超时 5–120 秒默认 30；单条语句超时 1–60 秒默认 10 且 ≤ 单条同步超时；补数最大天数 1–366 默认 31；补数最大任务数 1–100000 默认 10000。
- 重试间隔 `min(retry_first_seconds × 2^(n−1), retry_max_seconds)`，n 为第几次重试。
- 内置视图名称 / 列名超过 63 字节：截到 56 字节 + `_` + `sha256(全名)` 前 6 位十六进制。
- 系统变量（顺序固定）：`job_id, tenant_id, tenant_name, file_name, template_code, template_version, confirmed_by, confirmed_at, official_at, synced_at, row_no, row_count`；撤销 / 删除记录时只有 `job_id, tenant_id, tenant_name, file_name, template_code, template_version` 有值。
- 本计划的实现决策（spec 未定）：`sys.confirmed_by` = 确认人 `users.id` 的字符串；`sys.row_count` = 明细粒度时该明细表跳过全空行后的行数，表头粒度与 `src_document` 中为所有明细表跳过全空行后的行数之和；`sys.synced_at` = 本次执行开始时间（UTC）。
- 健康信息：公开的 `/health`（`HealthResponse`）不加任何同步字段；改为管理员接口 `GET /api/v1/admin/sync/overview`，web-admin 健康页与数据同步页都用它（design D7 的 `health_service` 一行在 Task 19 同步修订）。
- 错误码前缀 `sync_`（`AppError(status, "sync_xxx", "error.sync_xxx")`），规则校验问题统一为 `Issue`（Task 6），前端按 `sync.issue.<code>` 渲染，缺文案时用后端 `message` / `fix`。
- 操作日志用 `audit_service.record(db, AuditEvent("admin", str(admin_id), action, target_type, target_id, "success"))`；`target_type` 为 `sync_target` / `sync_runtime` / `sync_rule` / `sync_events`。
- 提交步骤（`git commit`）只在负责人授权提交后执行；未授权时跳过提交、保留工作区改动，其余步骤照做。提交信息格式沿用仓库：`[api|web-admin|deploy|docs] <说明> (FR-ENTRY-0xx)`。
- 每个代码改动映射到 FR-ENTRY-010/011/012 或 FR-PLAT-006；不实现 spec 以外的能力（多实例消费、DDL 执行、自动清理记录等）。

## Review Focus

1. **模板版本漂移**：规则按模板当前版本保存，但任务由旧版本转换（补数时常见）或新版本删除了某字段 → 缺失来源取空值继续，不抛异常；若目标列 NOT NULL，则同步失败并指出步骤与列。测试：Task 7 `test_missing_field_in_older_version_renders_null`、Task 13 `test_missing_source_into_not_null_column_fails_with_column`。
2. **DBA 在规则保存后改表**（删列、改类型）→ 同步失败，`last_error.column` 指出列，进入重试；不写入半截数据。测试：Task 13 `test_dropped_target_column_fails_cleanly`。
3. **泰文与特殊字符**：`varchar(n)` 按字符数而非字节检查（"ไทย" 3 个字符）；SQL 字面量中的 `%`、`:`、`::` 不被当成参数。测试：Task 6 `test_varchar_length_counts_characters`、Task 10 `test_literals_with_percent_and_colon_are_untouched`。
4. **确认后立即删除结果**（进程处理前两条事件都在队列中）→ 合并处理，按当前状态为 NONE，同步库无该任务的行，两条记录都结束。测试：Task 14 `test_confirm_then_delete_before_worker_runs`。
5. **明细为空或全空**：明细表 0 行或所有行全空 → 表头照写，明细步骤删除旧行且不写新行（不对空列表调用 `executemany`），记录成功、行数 0。测试：Task 13 `test_empty_detail_table_writes_header_only`。

---

## 文件结构

后端（`services/api/`）：

| 文件 | 职责 |
|---|---|
| `app/models/sync.py` | 5 个 ORM 模型 |
| `alembic/versions/0026_result_sync.py` | 迁移 |
| `app/sync/__init__.py` | 空 |
| `app/sync/issues.py` | `Issue`、`IssueError` |
| `app/sync/rule_config.py` | 规则 `config` 的 pydantic 结构 |
| `app/sync/runtime.py` | 运行设置读写（`system_settings` key `sync.runtime`） |
| `app/sync/sources.py` | 模板来源目录、`JobContext`、来源取值 |
| `app/sync/values.py` | 转换链、按目标列类型的最终转换、视图 / 参数取值 |
| `app/sync/render.py` | 字段映射步骤渲染为行、逐列预览 |
| `app/sync/views.py` | 内置视图定义与取值 |
| `app/sync/sqlmode.py` | 占位符扫描、参数绑定、sqlglot 校验 |
| `app/sync/validate.py` | 规则草稿整体校验 |
| `app/sync/examples.py` | 预设草稿、示例 SQL、建表建议 |
| `app/sync/catalog.py` | 同步库表 / 列 / 唯一约束读取（60 秒缓存） |
| `app/sync/connection.py` | 同步库连接参数、会话参数、6 项连接检查 |
| `app/sync/jobdata.py` | 从业务库装载 `JobContext` |
| `app/sync/executor.py` | 在同步库一个事务内执行写入 / 删除 / 试运行 |
| `app/sync/worker.py` | 取事件、对账、合并、PURGE、重试 |
| `app/services/sync_service.py` | 确认 / 删除结果时登记事件 |
| `app/services/sync_target_service.py` | 同步库增改删、测试、默认值 |
| `app/services/sync_rule_service.py` | 规则增改、版本、复制、状态、来源、样例、预设、校验、预览、试运行 |
| `app/services/sync_event_service.py` | 记录查询、重试、删除（登记 PURGE）、补数、概览 |
| `app/schemas/sync.py` | 接口 DTO |
| `app/routers/admin_sync.py` | `/api/v1/admin/sync/*` |
| `tests/unit/sync/` | 纯函数单元测试 |
| `tests/integration/sync_fixtures.py` | 测试同步库与写入账号 fixture、PO 模板与任务 helper |
| `tests/integration/test_sync_*.py` | 集成测试 |

修改：`app/services/data_source_security.py`、`app/services/review_service.py`、`app/services/job_service.py`、`app/models/__init__.py`、`app/main.py`、`app/cli.py`、`tests/integration/db_fixtures.py`（`_truncate_all` 覆盖新表）。

部署：`scripts/deploy/sync-db.sql`（新）、`db-roles.sh`、`db-roles.sql`、`compose.yaml`、`env.example`、`backup.sh`、`restore-check.sh`；测试 `scripts/tests/sync-db.test.sh`（新）、`db-roles.test.sh`、`compose-config.test.sh`、`backup.test.sh`、`restore-check.test.sh`。

前端（`apps/web-admin/src/`）：`services/sync.ts`；`i18n/sync.zh.ts`、`i18n/sync.en.ts`（并入 `zh.ts` / `en.ts`）；`pages/sync/` 下 `SyncTargetsPage.tsx`、`SyncSettingsPage.tsx`、`SyncRulesPage.tsx`、`RuleWizard.tsx`、`StepEditor.tsx`、`FieldMappingTable.tsx`、`SqlStepEditor.tsx`、`DryRunPanel.tsx`、`SyncEventsPage.tsx`、`BackfillDialog.tsx`、`DdlDialog.tsx`、`issues.ts` 与对应 `*.test.tsx`；修改 `App.tsx`、`layout/AdminLayout.tsx`、`pages/HealthPage.tsx`。

文档：`docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md`（新）、`AGENTS.md`、`docs/30-design/Data-Model.md`、`Architecture.md`、`API-Spec.md`、`docs/10-product/Glossary.md`、`docs/deployment/README.md`、`docs/20-requirements/Requirements-Index.md`、EPIC-04 文件。

---

### Task 1: 同步库 SQL 模板、默认同步库与业务库 CONNECT 收紧

**Files:**
- Create: `scripts/deploy/sync-db.sql`
- Modify: `scripts/deploy/db-roles.sh`、`scripts/deploy/db-roles.sql:22-24`
- Create: `scripts/tests/sync-db.test.sh`
- Modify: `scripts/tests/db-roles.test.sh`
- Create: `services/api/tests/integration/sync_fixtures.py`
- Test: `services/api/tests/integration/test_sync_db_roles.py`

**Interfaces:**
- Produces（测试 fixture，后续集成测试都用）:
  - `SYNC_DB = "saiflow_sync_test"`、`SYNC_DB_B = "saiflow_sync_test_b"`、`SYNC_USER = "saiflow_sync_test_writer"`、`SYNC_USER_B = "saiflow_sync_test_writer_b"`、`SYNC_PASSWORD = "local-sync"`
  - `async def ensure_sync_db(settings, db: str, user: str, password: str) -> None`：在测试 PG 上按 `sync-db.sql` 相同的语句建库、账号与授权（文件头注释写明“镜像 scripts/deploy/sync-db.sql，改一处必须改另一处”）；并 `REVOKE CONNECT ON DATABASE <测试业务库> FROM PUBLIC`。
  - fixture `sync_db`（session 级，建 A、B 两库）与 `sync_conn`（以超级账号连接 `SYNC_DB` 的 psycopg 连接，每个测试结束时 `DROP` public 中的全部表）。

- [ ] **Step 1: 写静态检查 `scripts/tests/sync-db.test.sh`（沿用 `lib.sh` 的 `check`）**

断言 `sync-db.sql` 包含以下精确文本：`\getenv sync_password SYNC_DB_PASSWORD`、`\gexec`、`NOSUPERUSER NOCREATEDB NOCREATEROLE`、`CONNECTION LIMIT 5`、`REVOKE CONNECT, TEMPORARY ON DATABASE :"sync_db" FROM PUBLIC;`、`GRANT CONNECT, TEMPORARY ON DATABASE :"sync_db" TO :"sync_user";`、`REVOKE CREATE ON SCHEMA public FROM PUBLIC;`、`GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO :"sync_user";`、`ALTER DEFAULT PRIVILEGES FOR ROLE`、`GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO :"sync_user";`，且不包含 `PASSWORD '`（口令不硬编码）。在 `db-roles.test.sh` 增加：`db-roles.sql` 含 `REVOKE CONNECT ON DATABASE saiflow FROM PUBLIC;` 与 `GRANT CONNECT ON DATABASE saiflow TO saiflow_v3_reporter;`；`db-roles.sh` 以 `-v sync_db=saiflow_sync -v sync_user=saiflow_sync_writer` 调用 `sync-db.sql` 并传入 `-e SYNC_DB_PASSWORD`。

- [ ] **Step 2: 写集成测试 `test_sync_db_roles.py`（AC-FR-ENTRY-010-01）**

```python
async def test_writer_cannot_connect_business_db(sync_db, migrated_db): ...
    # psycopg.AsyncConnection.connect(dbname=migrated_db.db_name, user=SYNC_USER, password=SYNC_PASSWORD)
    # -> raises psycopg.OperationalError（"permission denied for database"）
async def test_writer_cannot_connect_other_sync_db(sync_db): ...  # SYNC_USER -> SYNC_DB_B 被拒
async def test_writer_cannot_create_table(sync_db): ...  # CREATE TABLE x(a int) -> InsufficientPrivilege
async def test_writer_can_create_temp_table_and_dml(sync_db, sync_conn): ...
    # 超级账号建 public.t(a int)；writer 能 INSERT/SELECT/UPDATE/DELETE t，能 CREATE TEMP TABLE
async def test_ensure_sync_db_is_idempotent(migrated_db): ...  # 连续执行两次不报错
```

- [ ] **Step 3: 运行，确认失败**

Run: `bash scripts/tests/sync-db.test.sh; bash scripts/tests/db-roles.test.sh; (cd services/api && uv run pytest tests/integration/test_sync_db_roles.py -v)`
Expected: 静态检查 FAIL（文件不存在）；pytest FAIL（`sync_fixtures` 不存在）。

- [ ] **Step 4: 实现 `sync-db.sql`、`db-roles.sh`、`db-roles.sql`、`sync_fixtures.py`**

`sync-db.sql` 按 design D1 的顺序：`\getenv` → `SELECT 'CREATE ROLE …' WHERE NOT EXISTS … \gexec` → `ALTER ROLE :"sync_user" LOGIN PASSWORD :'sync_password' NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 5` → `SELECT 'CREATE DATABASE …' WHERE NOT EXISTS … \gexec` → REVOKE / GRANT CONNECT, TEMPORARY → `\connect :"sync_db"` → schema 与表 / 序列 / 默认权限。`SYNC_DB_PASSWORD` 为空时脚本 `\quit` 前打印提示并以非零退出。`db-roles.sh` 读取 `.env` 中 `SYNC_DB_PASSWORD`（与 `REPORT_DB_PASSWORD` 相同的去引号逻辑），先执行 `db-roles.sql`，再执行 `sync-db.sql`。

- [ ] **Step 5: 运行，确认通过**

Run: 同 Step 3
Expected: 所有 `check` 为 ok；pytest 5 passed。

- [ ] **Step 6: Commit**

```bash
git add scripts/deploy/sync-db.sql scripts/deploy/db-roles.sh scripts/deploy/db-roles.sql scripts/tests/sync-db.test.sh scripts/tests/db-roles.test.sh services/api/tests/integration/sync_fixtures.py services/api/tests/integration/test_sync_db_roles.py
git commit -m "[deploy] add sync database template and isolate database CONNECT (FR-ENTRY-010)"
```

### Task 2: 同步进程服务、环境变量、全库备份与部署文档

**Files:**
- Modify: `scripts/deploy/compose.yaml`（在 `saiflow-be-ocr` 之后新增服务）、`scripts/deploy/env.example`、`scripts/deploy/backup.sh`、`scripts/deploy/restore-check.sh`
- Modify: `scripts/tests/compose-config.test.sh`、`scripts/tests/backup.test.sh`、`scripts/tests/restore-check.test.sh`、`scripts/tests/fakes/*`（按现有假 docker / gsutil 方式扩展）
- Modify: `docs/deployment/README.md`

**Interfaces:**
- Consumes: Task 1 的 `sync-db.sql`。
- Produces: 服务名 `saiflow-be-sync`，命令 `["python", "-m", "app.cli", "sync-worker-loop"]`（CLI 在 Task 14 实现）；备份文件名 `<db>-<UTC>.dump`（业务库仍为 `saiflow-<UTC>.dump`）。

- [ ] **Step 1: 写失败的脚本测试**

- `compose-config.test.sh`：`saiflow-be-sync` 存在、command 为 `sync-worker-loop`、环境含 `DATA_SOURCE_KEY`、不含 `SYNC_DB_PASSWORD`。
- `backup.test.sh`（AC-FR-PLAT-006-01）：假 `psql` 返回 `saiflow`、`saiflow_sync`、`saiflow_sync_b` 三个库（查询 `SELECT datname FROM pg_database WHERE NOT datistemplate AND datname <> 'postgres'`），断言产生 3 个 dump 并各自上传；让 `saiflow_sync_b` 的 `pg_dump` 失败时，另两个仍上传，脚本以非零退出并打印失败库名。
- `restore-check.test.sh`（AC-FR-PLAT-006-05）：对三份 dump 都执行恢复校验，任一失败即非零退出。

- [ ] **Step 2: 运行，确认失败**

Run: `bash scripts/tests/compose-config.test.sh; bash scripts/tests/backup.test.sh; bash scripts/tests/restore-check.test.sh`
Expected: 新增断言 FAIL。

- [ ] **Step 3: 实现**

`compose.yaml` 复用 `*common` 与 `saiflow-be-ocr` 的业务库环境变量，加 `DATA_SOURCE_KEY: ${DATA_SOURCE_KEY:-}`、`DATA_SOURCE_ALLOWED_HOSTS`。`env.example` 增加 `SYNC_DB_PASSWORD=`，注释“仅 db-roles.sh 创建默认同步账号用，应用不读取”。`backup.sh` 先列库，逐库 dump 与上传，汇总失败后退出码 1。`docs/deployment/README.md` 增加：`SYNC_DB_PASSWORD` 与 GitHub Secrets、部署后在“数据同步 › 同步库”点击“使用默认同步库”的步骤、新增同步库命令 `SYNC_DB_PASSWORD=… psql -v sync_db=… -v sync_user=… -f sync-db.sql`、DBA 用 `POSTGRES_USER` 建表与其他 schema 的授权语句、下游只读账号示例 SQL（`GRANT CONNECT` + `GRANT SELECT` + `CONNECTION LIMIT`）。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: 全部 ok。

- [ ] **Step 5: Commit**

```bash
git add scripts/deploy scripts/tests docs/deployment/README.md
git commit -m "[deploy] run the sync worker and back up every database in the instance (FR-ENTRY-011, FR-PLAT-006)"
```

### Task 3: 数据模型与迁移 0026

**Files:**
- Create: `services/api/app/models/sync.py`
- Modify: `services/api/app/models/__init__.py`（导入并加入 `__all__`）
- Create: `services/api/alembic/versions/0026_result_sync.py`
- Modify: `services/api/tests/integration/db_fixtures.py`（`_truncate_all` 清理 5 张新表与 `system_settings` 的 `sync.runtime`）
- Test: `services/api/tests/integration/test_sync_schema.py`
- Modify: `docs/30-design/Data-Model.md`、`docs/10-product/Glossary.md`

**Interfaces:**
- Produces（ORM，`saiflow_v3`）:
  - `SyncTarget`: `id bigint identity`、`name text unique`、`description text default ''`、`host`、`port int (1–65535)`、`database`、`schema default 'public'`、`username`、`password_cipher`、`ssl_mode text check in ('disable','require','verify-full')`、`status text check in ('ENABLED','DISABLED') default 'ENABLED'`、`revision int default 1`、`last_check jsonb null`、`created_by_admin_id`、`updated_by_admin_id`、`created_at`、`updated_at`。
  - `SyncRule`: `id`、`name text unique`、`description`、`target_id → sync_targets.id`、`template_id → document_templates.id`、`tenant_id → tenants.id null`、`status check in ('ACTIVE','PAUSED','DISABLED')`、`version int`、`config jsonb`、`revision int`、创建 / 修改人与时间。
  - `SyncRuleVersion`: PK `(rule_id, version)`、`config jsonb`、`created_by_admin_id`、`created_at`。
  - `SyncEvent`: `id bigint identity`、`job_id text → ocr_jobs.id`、`tenant_id bigint`、`target_id`、`rule_id`、`trigger check in ('CONFIRM','RESULT_DELETED','RETRY','BACKFILL','RECORD_DELETE')`、`action text null check in ('WRITE','REVOKE','PURGE','NONE')`、`rule_version int null`、`status check in ('PENDING','RETRYING','SUCCEEDED','FAILED') default 'PENDING'`、`attempts int default 0`、`next_attempt_at timestamptz default now()`、`step_rows jsonb null`、`duration_ms int null`、`last_error jsonb null`、`note text null`、`created_at`、`finished_at null`。
  - `SyncState`: PK `(job_id, rule_id)`、`target_id`、`rule_version`、`tenant_id`、`tenant_name`、`file_name`、`template_code`、`template_version int`、`synced_at`。
  - 索引：`ix_sync_events_due (next_attempt_at) WHERE status IN ('PENDING','RETRYING')`、`(rule_id, created_at)`、`(target_id, created_at)`、`(job_id, rule_id)`。

- [ ] **Step 1: 写集成测试**

```python
async def test_sync_tables_exist_with_checks(migrated_db): ...
    # 5 张表 to_regclass 非空；插入 status='BOGUS' 的 sync_events 违反 check
async def test_app_role_can_write_sync_tables(app_role_db): ...
    # saiflow_v3_app 能 INSERT/UPDATE/DELETE sync_events
async def test_due_index_is_partial(db): ...
    # pg_indexes 中 ix_sync_events_due 的 indexdef 含 "WHERE"
```
并在 `tests/integration/test_migrations.py` 现有往返测试中确认 head 为 `0026`（如该文件按 head 断言）。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_schema.py tests/integration/test_migrations.py -v`
Expected: FAIL（表不存在）。

- [ ] **Step 3: 实现模型与迁移**

迁移按 `0024` 的写法使用冻结定义；授权沿用 0003 的默认权限（`ALTER DEFAULT PRIVILEGES` 已覆盖新表；仍显式 `GRANT SELECT, INSERT, UPDATE, DELETE` 到 `saiflow_v3_app`，并用 `DO $$ … IF EXISTS role` 包裹）。`downgrade` 逆序删表并 `DELETE FROM system_settings WHERE key = 'sync.runtime'`。同时更新 `Data-Model.md`（5 张表、`sync.runtime`、版本历史）与 `Glossary.md`（同步库 / 同步规则 / 写入步骤 / 内置视图 / 同步记录）。

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/integration/test_sync_schema.py tests/integration/test_migrations.py -v && uv run alembic upgrade head && uv run alembic downgrade -1 && uv run alembic upgrade head`（仅在测试库环境变量下执行）
Expected: PASS；往返成功。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/models services/api/alembic/versions/0026_result_sync.py services/api/tests/integration docs/30-design/Data-Model.md docs/10-product/Glossary.md
git commit -m "[api] add sync target, rule, event and state tables (FR-ENTRY-010, FR-ENTRY-011)"
```

### Task 4: 口令加密参数化、运行设置与 ADR-011

**Files:**
- Modify: `services/api/app/services/data_source_security.py:195-223`
- Create: `services/api/app/sync/__init__.py`、`services/api/app/sync/runtime.py`
- Test: `services/api/tests/unit/sync/test_runtime.py`、`services/api/tests/unit/test_data_source_security.py`（追加）
- Create: `docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md`
- Modify: `AGENTS.md`（规则 7 与 Version History 3.3.0）

**Interfaces:**
- Produces:
  - `encrypt_secret(settings: Settings, plain: str, context: bytes) -> str`、`decrypt_secret(settings: Settings, cipher: str, context: bytes) -> str`（失败抛 503 `data_source_unavailable`，与现有一致）；`encrypt_password` / `decrypt_password` 改为调用它们。
  - `sync_target_context(target_id: int) -> bytes` = `f"sync:target:{target_id}".encode()`
  - `app/sync/runtime.py`: `class RuntimeSettings(BaseModel)`（字段名见 design D8：`enabled, poll_seconds, max_retries, retry_first_seconds, retry_max_seconds, job_timeout_seconds, statement_timeout_seconds, backfill_max_days, backfill_max_jobs, revision, updated_by_admin_id`）；`DEFAULTS: RuntimeSettings`（`revision=0`）；`async def load_runtime(db: AsyncSession) -> RuntimeSettings`；`async def save_runtime(db: AsyncSession, body: RuntimeSettings, admin_id: int) -> RuntimeSettings`（`body.revision` 不等于当前值 → 409 `sync_revision_conflict`；校验失败 → 422 `sync_runtime_invalid`，`details` 列出字段；成功 `revision + 1` 并写操作日志 `sync.runtime.save`）；`def retry_delay(rt: RuntimeSettings, n: int) -> int`。

- [ ] **Step 1: 写单元测试**

```python
def test_defaults_match_spec():
    assert DEFAULTS.model_dump(exclude={"revision", "updated_by_admin_id"}) == {
        "enabled": True, "poll_seconds": 5, "max_retries": 8, "retry_first_seconds": 10,
        "retry_max_seconds": 7200, "job_timeout_seconds": 30, "statement_timeout_seconds": 10,
        "backfill_max_days": 31, "backfill_max_jobs": 10000}
def test_statement_timeout_above_job_timeout_rejected():  # AC-FR-ENTRY-010-06
    with pytest.raises(ValidationError):
        RuntimeSettings(**{**DEFAULTS.model_dump(), "statement_timeout_seconds": 40, "job_timeout_seconds": 30})
@pytest.mark.parametrize("field,bad", [("poll_seconds", 0), ("poll_seconds", 61), ("max_retries", 21),
    ("retry_first_seconds", 4), ("retry_max_seconds", 59), ("job_timeout_seconds", 121),
    ("backfill_max_days", 367), ("backfill_max_jobs", 100001)])
def test_out_of_range_rejected(field, bad): ...
def test_retry_delay_doubles_and_caps():
    assert [retry_delay(DEFAULTS, n) for n in (1, 2, 3, 10, 11)] == [10, 20, 40, 5120, 7200]
def test_sync_cipher_bound_to_target_id(settings_with_key):
    c = encrypt_secret(settings_with_key, "pw", sync_target_context(1))
    assert decrypt_secret(settings_with_key, c, sync_target_context(1)) == "pw"
    with pytest.raises(AppError): decrypt_secret(settings_with_key, c, sync_target_context(2))
    with pytest.raises(AppError): decrypt_password(settings_with_key, c, tenant_id=1, source_id=1)
```
`load_runtime` / `save_runtime` 的 409 与操作日志在 Task 16 的接口测试中覆盖。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_runtime.py tests/unit/test_data_source_security.py -v`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现**

`RuntimeSettings` 用 `Field(ge, le)` 表达范围，`model_validator` 检查语句超时 ≤ 单条同步超时。写 ADR-011（背景：规则 7；决定：报表数据源与同步库口令由管理员在界面填写，AES-GCM 加密存 PostgreSQL，密钥只在环境变量；后果与约束：不回显、不记录、密钥缺失 503、轮换方法为重新填写口令），修订 AGENTS.md 规则 7 加一句“例外见 ADR-011”并写版本历史。

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/unit/sync/test_runtime.py tests/unit/test_data_source_security.py tests/integration/test_data_sources.py -v`
Expected: PASS（数据源原有测试不变）。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/services/data_source_security.py services/api/app/sync services/api/tests/unit docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md AGENTS.md
git commit -m "[api] parameterize credential encryption and add sync runtime settings (FR-ENTRY-010)"
```

### Task 5: 同步库连接检查、表结构读取与同步库服务

**Files:**
- Create: `services/api/app/sync/connection.py`、`services/api/app/sync/catalog.py`、`services/api/app/services/sync_target_service.py`
- Test: `services/api/tests/unit/sync/test_connection_rules.py`、`services/api/tests/integration/test_sync_targets.py`

**Interfaces:**
- Consumes: Task 4 `encrypt_secret` / `decrypt_secret` / `sync_target_context`、`load_runtime`；`data_source_security.allowed_address`；`data_source_connection._addresses`。
- Produces:
  - `@dataclass TargetDraft(name, description, host, port, database, schema, username, password: str | None, ssl_mode, id: int | None = None)`
  - `@dataclass CheckItem(code: Literal["host","not_business","unique","connect","no_admin_role","privileges","no_business_access"], ok: bool, detail: str, fix: str | None)`；`@dataclass CheckReport(ok: bool, items: list[CheckItem], server_version: str | None, current_user: str | None)`
  - `async def check_target(settings: Settings, draft: TargetDraft, password: str, others: list[SyncTarget]) -> CheckReport`（design D8 的 6 项检查，连接本身单列为 `connect`，共 7 项，按上面 `code` 的顺序；前一项失败后其余标 `ok=False, detail="skipped"`；`privileges` 同时检查 schema USAGE、无 schema / 数据库 CREATE、有 TEMPORARY）
  - `def session_options(schema: str, rt: RuntimeSettings) -> str`（`-c statement_timeout=… -c lock_timeout=3000 -c search_path=<schema> -c idle_in_transaction_session_timeout=<(job_timeout+5)*1000>`）
  - `async def connect(settings: Settings, target: SyncTarget, rt: RuntimeSettings) -> psycopg.AsyncConnection`（`autocommit=False`，`connect_timeout=5`，`application_name=saiflow-sync`）
  - `@dataclass ColumnInfo(name, data_type, udt_name, char_max: int | None, precision: int | None, scale: int | None, nullable: bool, has_default: bool)`；`@dataclass TableInfo(name, columns: dict[str, ColumnInfo], uniques: list[tuple[str, ...]])`
  - `async def read_tables(conn, schema: str) -> dict[str, TableInfo]`；`class CatalogCache`（`get(target_id, revision, loader) -> dict[str, TableInfo]`，TTL 60 秒）
  - `sync_target_service`: `list_targets(db)`、`get_target(db, id)`、`defaults(settings) -> dict`（`host=settings.db_host, port=settings.db_port, database="saiflow_sync", schema="public", username="saiflow_sync_writer", ssl_mode="disable"`）、`test_target(db, settings, draft) -> CheckReport`、`save_target(db, settings, draft, revision: int | None, admin_id) -> SyncTarget`（检查不通过 422 `sync_target_check_failed`，`details=report`；`revision` 冲突 409）、`set_status(db, id, status, revision, admin_id)`、`delete_target(db, id, admin_id)`（被规则引用 → 409 `sync_target_in_use`，`details.rules=[{id,name}]`）、`target_out(t) -> dict`（含 `password_configured: True`，不含 `password_cipher`）。

- [ ] **Step 1: 写单元测试（主机与 SSL 规则，无网络）**

```python
def test_disable_ssl_only_for_platform_host(): ...   # ssl_mode="disable" 且 host 不是 db_host -> host 项失败
def test_host_not_allowed(): ...                     # host 不在 db_host / DATA_SOURCE_ALLOWED_HOSTS -> code "host" 失败
def test_session_options_values():
    assert session_options("public", DEFAULTS) == ("-c statement_timeout=10000 -c lock_timeout=3000 "
        "-c search_path=public -c idle_in_transaction_session_timeout=35000")
```

- [ ] **Step 2: 写集成测试（AC-FR-ENTRY-010-04，以及 -02 的测试部分）**

```python
async def test_default_target_passes_all_checks(db, sync_db, app_settings):
    report = await sync_target_service.test_target(db, app_settings, draft(SYNC_DB, SYNC_USER))
    assert report.ok and [i.code for i in report.items] == ["host","not_business","unique","connect","no_admin_role","privileges","no_business_access"]
    assert report.server_version.startswith("PostgreSQL")
@pytest.mark.parametrize("case,code", [
    ("business_db", "not_business"), ("superuser", "no_admin_role"),
    ("create_on_schema", "privileges"), ("can_connect_business", "no_business_access"),
    ("host_denied", "host"), ("duplicate", "unique")])
async def test_rejected_configs(case, code, ...): ...
    # save_target 抛 AppError(422)，report 中 code 项 ok=False；已保存的同步库行与 revision 不变
async def test_blank_password_reuses_saved_cipher(...): ...
async def test_delete_referenced_target_409_lists_rules(...): ...
async def test_read_tables_returns_columns_and_uniques(sync_conn, ...): ...
    # po_header(saiflow_job_id text primary key, po_no varchar(50) not null, total numeric(14,2))
    # -> uniques == [("saiflow_job_id",)]；po_no.char_max == 50；total.precision == 14, scale == 2
```
"create_on_schema" 与 "can_connect_business" 在 fixture 中临时建对应账号并在测试后删除。

- [ ] **Step 3: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_connection_rules.py tests/integration/test_sync_targets.py -v`
Expected: FAIL（模块不存在）。

- [ ] **Step 4: 实现**

新建时先 `INSERT` 得到 id（`password_cipher` 先置空串），再加密回写，同一事务提交。检查第 6 项用同一凭据连接 `settings.db_name`，任何连接成功即失败并立即关闭。`last_check` 写入 `{at, ok, server_version, items}`。所有写操作写操作日志（`sync.target.test/save/status/delete`，`target_id` = 同步库 id）。

- [ ] **Step 5: 运行，确认通过**

Run: 同 Step 3
Expected: PASS。

- [ ] **Step 6: Commit**

```bash
git add services/api/app/sync/connection.py services/api/app/sync/catalog.py services/api/app/services/sync_target_service.py services/api/tests
git commit -m "[api] manage sync targets with connection safety checks (FR-ENTRY-010)"
```

### Task 6: 问题结构、可用来源与取值转换

**Files:**
- Create: `services/api/app/sync/issues.py`、`services/api/app/sync/sources.py`、`services/api/app/sync/values.py`、`services/api/app/sync/rule_config.py`（本任务只含 `Transform`）、`services/api/tests/unit/sync/helpers.py`
- Test: `services/api/tests/unit/sync/test_sources.py`、`services/api/tests/unit/sync/test_values.py`

**Interfaces:**
- Consumes: Task 5 `ColumnInfo`；`ocr/templates/normalize.py` 的 `is_empty`、`_CURRENCY_RE`、`BUDDHIST_OFFSET`（只导入，不改）。
- Produces:
  - `@dataclass(frozen=True) Issue(code: str, location: str, message: str, fix: str | None = None, params: dict = {}, line: int | None = None, column: int | None = None, severity: Literal["error","warning"] = "error")`；`class IssueError(Exception)`（`.issue: Issue`）；`def issues_error(issues: list[Issue]) -> AppError`（422 `sync_rule_invalid`，`details={"errors": […], "warnings": […]}`）。
  - `SYS_VARS`、`REVOKE_SYS_VARS`（见 Global Constraints）。
  - `@dataclass(frozen=True) FieldDef(group: str, key: str, type: str, name: str)`；`TableDef(group: str, key: str, name: str, columns: tuple[FieldDef, ...])`；`Catalog(fields: dict[str, FieldDef], tables: dict[str, TableDef], has_sys_group: bool)`，键分别为 `"分组.字段"`、`"分组.表"`。
  - `def catalog_from_groups(groups: list[dict]) -> Catalog`
  - `@dataclass JobContext(catalog: Catalog, structured: dict, sys: dict[str, Any])`
  - `def field_value(ctx: JobContext, path: str) -> Any`（接受 `分组.字段` 与 `doc.分组.字段`；缺失 → None）
  - `def detail_rows(ctx: JobContext, table_path: str) -> list[dict]`（跳过所有列为空的行，保持顺序）
  - `def resolve_param_name(catalog: Catalog, name: str) -> tuple[Literal["field","sys"], str]`（`row.` 或 `sys.row_no` → `IssueError("sync_param_row_unavailable")`；未知 → `IssueError("sync_param_unknown")`）
  - `values.py`:
    - `def apply_transforms(value: Any, transforms: list[Transform]) -> Any`（Transform 见 Task 9 的 `rule_config.Transform`；本任务先在 `rule_config.py` 中只定义 `Transform` 模型）
    - `def clean_number(value: Any) -> Decimal`（去千分位、空白、货币符号 `฿ บาท $ € THB` 等；`(1,234.50)` → `-1234.50`；失败抛 `ValueError`）
    - `def parse_date(value: Any, order: Literal["DMY","MDY","YMD"] = "DMY") -> date`（分隔符 `/ - .`；年份 ≥2400 减 543；ISO `YYYY-MM-DD` 任何顺序都接受）
    - `def coerce(value: Any, col: ColumnInfo, *, date_order: str = "DMY") -> Any`（按 design D5“最终类型转换”；不支持的类型抛 `ValueError("unsupported_type")`）
    - `def view_value(ftype: str, value: Any) -> Any`（integer → int、decimal/amount → Decimal、date → date、其他 → str；空 → None）
    - `def param_value(kind: Literal["text","int","number","date","timestamp","bool","json"], value: Any) -> Any`
    - `SUPPORTED_TYPES: frozenset[str]`（`text, character varying, character, smallint, integer, bigint, numeric, real, double precision, date, timestamp without time zone, timestamp with time zone, boolean, json, jsonb`）

- [ ] **Step 1: 写单元测试**

```python
def test_sys_values_and_missing_field():  # AC-FR-ENTRY-012-01
    ctx = po_context(template_code="purchase_order", template_version=3,
                     official_at=datetime(2026, 12, 2, 3, 0, tzinfo=UTC))
    assert ctx.sys["template_code"] == "purchase_order" and ctx.sys["template_version"] == 3
    assert ctx.sys["official_at"] == datetime(2026, 12, 2, 3, 0, tzinfo=UTC)  # 10:00 +07:00
    assert field_value(ctx, "header.foo") is None
def test_doc_prefix_reaches_group_named_sys(): ...
def test_detail_rows_skip_all_empty(): ...  # 3 行其中 1 行全空 -> 2 行
def test_row_param_rejected():
    with pytest.raises(IssueError) as e: resolve_param_name(cat, "row.sku")
    assert e.value.issue.code == "sync_param_row_unavailable"
def test_amount_thai_date_and_map():  # AC-FR-ENTRY-012-08
    assert coerce(apply_transforms("฿1,234.505", [T("number"), T("round", places=2)]), NUMERIC_14_2) == Decimal("1234.51")
    assert coerce("15/03/2567", DATE) == date(2024, 3, 15)
    assert apply_transforms("Paid", [T("map", values={"Paid": "P", "Unpaid": "U"}, else_="null")]) == "P"
def test_integer_from_text_fails():  # AC-FR-ENTRY-012-09 的取值部分
    with pytest.raises(ValueError): coerce("abc", INTEGER)
def test_varchar_length_counts_characters():  # Review Focus 3
    assert coerce("ไทย", VARCHAR_3) == "ไทย"
    with pytest.raises(ValueError): coerce("สวัสดี", VARCHAR_3)
def test_round_half_up_decimal():
    assert apply_transforms("2.675", [T("round", places=2)]) == Decimal("2.68")
def test_parenthesized_negative(): assert clean_number("(1,234.50)") == Decimal("-1234.50")
def test_integer_with_nonzero_fraction_fails(): ...  # "1.5" -> integer ValueError；"2.00" -> 2
def test_numeric_precision_overflow_fails(): ...     # numeric(5,2) 写 "12345.6" -> ValueError
def test_timestamp_without_zone_is_bangkok(): ...    # "2026-12-02 10:00" -> 2026-12-02T03:00Z
@pytest.mark.parametrize("text,expected", [("是", True), ("NO", False), ("1", True), ("0", False)])
def test_boolean_words(text, expected): ...
def test_left_prefix_suffix_replace_trim_upper(): ...  # 每个 op 一次断言；prefix/suffix 空值时不加
def test_map_else_keep_null_value(): ...
```
`po_context(...)`、列常量（`NUMERIC_14_2`、`DATE`、`INTEGER`、`VARCHAR_3`）放在 `tests/unit/sync/helpers.py`，PO 模板 groups 与 design 示例一致（`header.po_no/order_date/payment`、`vendor.name/branch`、`summary.grand_total`、`items.goods{sku, qty(decimal), unit_price(amount)}`）。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_sources.py tests/unit/sync/test_values.py -v`
Expected: FAIL（模块不存在）。

- [ ] **Step 3: 实现**

`trim` 同时压缩连续空白；文本转换作用于 `str(value)`，`None` 原样穿过；`map` 先 trim 再精确匹配；`round` 使用 `Decimal.quantize(ROUND_HALF_UP)`。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync services/api/tests/unit/sync
git commit -m "[api] resolve sync sources and convert values (FR-ENTRY-012)"
```

### Task 7: 规则配置结构与字段映射渲染

**Files:**
- Modify: `services/api/app/sync/rule_config.py`
- Create: `services/api/app/sync/render.py`
- Test: `services/api/tests/unit/sync/test_render.py`

**Interfaces:**
- Consumes: Task 6 全部。
- Produces:
  - `rule_config.py`（pydantic，`extra="forbid"`，JSON 字段名与 design D5 一致；`with`、`else` 用别名）：`Transform`、`Source`（`kind: Literal["field","row","sys","const","concat"]`、`path`、`name`、`value`、`parts: list[Source] | None`、`skip_empty: bool = True`）、`ColumnMap`、`Grain`、`SqlSpec`、`Step`、`RuleConfig`（`steps` 1..10，步骤 `key` 匹配 `^[a-z][a-z0-9_]{0,31}$`）。只做结构校验，语义校验在 Task 9。
  - `@dataclass CellPreview(column: str, raw: Any, value: Any, error: str | None)`
  - `@dataclass RenderedStep(rows: list[dict[str, Any]], cells: list[list[CellPreview]])`（`rows` 每行只含已映射列）
  - `def source_value(ctx: JobContext, src: Source, row: dict | None, row_no: int | None, row_count: int) -> Any`
  - `def render_fields_step(step: Step, ctx: JobContext, table: TableInfo, *, collect: bool = False) -> RenderedStep`（转换失败时：`on_error="FAIL"` 抛 `RenderError(step=step.key, column, row_no, raw)`，`raw` 截断到 100 字符；`collect=True` 时不抛，记入 `CellPreview.error`）
  - `class RenderError(Exception)`（属性 `step, column, row_no, raw, reason`）

- [ ] **Step 1: 写单元测试**

```python
def test_header_and_lines_render():  # AC-FR-ENTRY-012-02 渲染部分
    header, lines = render_both(po_config(), po_context(goods=[ROW1, EMPTY_ROW, ROW2]))
    assert len(header.rows) == 1 and [r["row_no"] for r in lines.rows] == [1, 2]
def test_document_row_with_concat():  # AC-FR-ENTRY-012-04
    row = render_header(po_context(po_no="PO-0012", vendor_name="ACME", vendor_branch="HQ")).rows[0]
    assert row["po_no"] == "PO-0012" and row["vendor"] == "ACME / HQ" and row["saiflow_job_id"] == JOB_ID
def test_concat_skip_empty_drops_following_separator():
    assert render_header(po_context(vendor_name="ACME", vendor_branch="")).rows[0]["vendor"] == "ACME"
def test_require_column_filters_rows(): ...      # sku 为空的行不写，行号仍从 1 连续
def test_line_grain_can_use_header_field(): ...  # 每行 po_no 来自 header.po_no
def test_default_used_when_empty(): ...          # pay_status 为空 -> 默认 "U"
def test_on_error_null_writes_none():            # AC-FR-ENTRY-012-09 的 NULL 分支
    assert render_lines(qty="abc", on_error="NULL").rows[0]["qty"] is None
def test_on_error_fail_reports_step_column_row_raw():
    with pytest.raises(RenderError) as e: render_lines(qty="abc", on_error="FAIL")
    assert (e.value.step, e.value.column, e.value.row_no, e.value.raw) == ("lines", "qty", 1, "abc")
def test_missing_field_in_older_version_renders_null():  # Review Focus 1
    assert render_header(po_context(drop_field="header.order_date")).rows[0]["order_date"] is None
def test_collect_mode_returns_cell_errors(): ...  # collect=True 不抛，CellPreview.error 非空
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_render.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

明细粒度：先 `detail_rows`，再按 `skip_empty_rows`（已映射 `row` 来源全空则跳过）与 `require_column` 过滤，最后连续编号 `sys.row_no`。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/rule_config.py services/api/app/sync/render.py services/api/tests/unit/sync
git commit -m "[api] render field-mapping steps into rows (FR-ENTRY-012)"
```

### Task 8: 内置视图定义与取值

**Files:**
- Create: `services/api/app/sync/views.py`
- Test: `services/api/tests/unit/sync/test_views.py`

**Interfaces:**
- Consumes: Task 6 `Catalog`、`JobContext`、`view_value`、`detail_rows`。
- Produces:
  - `def pg_name(name: str) -> str`（Global Constraints 的截断规则）
  - `@dataclass(frozen=True) ViewDef(name: str, source: str | None, columns: tuple[tuple[str, str, str], ...])`（`(列名, PG 类型, 来源路径)`；`source` 为 None 表示 `src_document`，否则为 `"分组.表"`）
  - `def view_defs(catalog: Catalog) -> dict[str, ViewDef]`（`src_document` 列：先表头字段 `分组__字段`，后 `sys__变量`（不含 `row_no`）；明细视图 `src_分组__表` 列：`sys__job_id`、`sys__row_no`、各明细列）
  - `SYS_VIEW_TYPES = {"tenant_id": "bigint", "template_version": "integer", "row_count": "integer", "confirmed_at": "timestamptz", "official_at": "timestamptz", "synced_at": "timestamptz"}`（其余 `text`）
  - `@dataclass ViewData(defn: ViewDef, rows: list[tuple])`
  - `def view_rows(defn: ViewDef, ctx: JobContext, *, revoke: bool, on_type_error: Literal["FAIL","NULL"]) -> ViewData`（`revoke=True` 时 `src_document` 只填 `REVOKE_SYS_VARS`，明细视图 0 行；转换失败且 FAIL 抛 `RenderError(step=<由调用方填>, column=<视图列名>, row_no, raw)`）
  - `def create_sql(defn: ViewDef) -> psycopg.sql.Composed`（`CREATE TEMP TABLE … (…) ON COMMIT DROP`）与 `def insert_sql(defn: ViewDef) -> psycopg.sql.Composed`

- [ ] **Step 1: 写单元测试**

```python
def test_document_view_columns_and_types():  # AC-FR-ENTRY-012-13 的定义部分
    d = view_defs(po_catalog())["src_document"]
    assert ("header__order_date", "date", "header.order_date") in d.columns
    assert ("summary__grand_total", "numeric", "summary.grand_total") in d.columns
    assert ("sys__tenant_id", "bigint", "sys.tenant_id") in d.columns
    assert all(c[0] != "sys__row_no" for c in d.columns)
def test_detail_view_rows_skip_empty_and_number():  # AC-FR-ENTRY-012-12 的取值部分
    data = view_rows(view_defs(po_catalog())["src_items__goods"], po_context(goods=[ROW_QTY_1200, EMPTY_ROW, ROW2]), revoke=False, on_type_error="FAIL")
    assert [r[1] for r in data.rows] == [1, 2] and data.rows[0][3] == Decimal("1200")
def test_document_view_thai_date():
    assert value_of(view_rows(DOC, po_context(order_date="15/03/2567"), ...), "header__order_date") == date(2024, 3, 15)
def test_revoke_fills_only_identity_sys(): ...  # 只有 6 个 sys__ 有值，明细视图 0 行
def test_long_names_truncated_with_hash():
    n = pg_name("src_" + "a" * 40 + "__" + "b" * 40)
    assert len(n.encode()) == 63 and re.fullmatch(r".{56}_[0-9a-f]{6}", n)
def test_type_error_null_and_fail(): ...
def test_create_sql_is_temp_on_commit_drop(): ...  # as_string 含 "CREATE TEMP TABLE" 与 "ON COMMIT DROP"
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_views.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

`create_sql` / `insert_sql` 需要 PG 类型文本，只允许 `SYS_VIEW_TYPES` 与 `bigint/numeric/date/text` 中的值（用 `psycopg.sql.SQL` 拼固定字面量）。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/views.py services/api/tests/unit/sync/test_views.py
git commit -m "[api] define built-in source views for SQL steps (FR-ENTRY-012)"
```

### Task 9: 规则草稿校验

**Files:**
- Create: `services/api/app/sync/validate.py`
- Test: `services/api/tests/unit/sync/test_validate.py`

**Interfaces:**
- Consumes: Task 5 `TableInfo`；Task 6 `Catalog`、`Issue`、`SUPPORTED_TYPES`；Task 7 `RuleConfig`；Task 10 `validate_step_sql`（SQL 步骤；Task 10 完成前该分支只返回空列表，Task 10 接入）。
- Produces: `@dataclass ValidationResult(errors: list[Issue], warnings: list[Issue])`；`def validate_rule(config: dict, catalog: Catalog, tables: dict[str, TableInfo], schema: str) -> ValidationResult`（先 pydantic 结构校验，结构错误转为 `Issue(code="sync_config_shape", location=<pydantic loc 转为 steps[0].columns[2] 形式>)`）。

错误码（`location` 精确到 `steps[i]`、`steps[i].columns[j]`、`steps[i].grain.table` 等）：`sync_step_key_duplicate`、`sync_table_missing`、`sync_column_missing`、`sync_column_type_unsupported`、`sync_column_duplicate`、`sync_source_missing`、`sync_row_source_outside_line`、`sync_row_source_wrong_table`、`sync_grain_table_missing`、`sync_link_column_missing`、`sync_link_column_not_job_id`、`sync_row_no_column_missing`、`sync_unique_missing`（`fix` = `ALTER TABLE <table> ADD UNIQUE (<cols>)`）；警告 `sync_not_null_unmapped`。

- [ ] **Step 1: 写单元测试**

```python
def test_unknown_field_rejected_with_location():  # AC-FR-ENTRY-012-05
    r = validate_rule(with_source(po_config(), 0, 2, "header.foo"), po_catalog(), po_tables(), "public")
    assert ("sync_source_missing", "steps[0].columns[2]") in codes(r.errors)
def test_missing_link_column_rejected(): ...  # link_column=None -> sync_link_column_missing at steps[0]
def test_upsert_without_unique_gives_alter_fix():  # AC-FR-ENTRY-012-18
    r = validate_rule(upsert_header(), po_catalog(), {"po_header": no_unique_header()}, "public")
    issue = only(r.errors, "sync_unique_missing")
    assert issue.fix == "ALTER TABLE po_header ADD UNIQUE (saiflow_job_id)"
def test_line_upsert_needs_row_no_unique(): ...  # 唯一约束须恰好是 (saiflow_job_id, row_no)
def test_unsupported_type_and_duplicate_column(): ...  # 映射到 bytea 列；同一列映射两次
def test_row_source_only_in_line_grain(): ...
def test_not_null_unmapped_is_warning_only(): ...  # tenant_id NOT NULL 未映射 -> warnings 非空，errors 为空
def test_design_po_example_is_valid():
    assert validate_rule(po_config(), po_catalog(), po_tables(), "public").errors == []
```
`po_config()` 即 design“方式一”的两步配置，写在 `tests/unit/sync/helpers.py`。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_validate.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现 `validate_rule`**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/validate.py services/api/tests/unit/sync
git commit -m "[api] validate sync rule drafts with locations and fixes (FR-ENTRY-012)"
```

### Task 10: SQL 方式：占位符、参数绑定与语句校验

**Files:**
- Create: `services/api/app/sync/sqlmode.py`
- Modify: `services/api/app/sync/validate.py`（SQL 步骤接入）
- Test: `services/api/tests/unit/sync/test_sqlmode.py`

**Interfaces:**
- Consumes: Task 6 `resolve_param_name`、`param_value`、`field_value`；Task 8 `view_defs`、`pg_name`。
- Produces:
  - `@dataclass(frozen=True) Param(name: str, kind: str, line: int, column: int)`；`@dataclass(frozen=True) ParsedSql(text: str, params: tuple[Param, ...])`（`text` 中占位符已换为 `%(p0)s…`，其余 `%` 已转义）
  - `def scan(sql: str) -> ParsedSql`（词法规则见 design D6；未知类型 → `IssueError("sync_param_type_unknown")`，带行列）
  - `def bind(parsed: ParsedSql, ctx: JobContext, *, revoke: bool) -> dict[str, Any]`（转换失败抛 `RenderError`）
  - `def used_views(sql: str, catalog: Catalog) -> set[str]`
  - `def validate_step_sql(step_index: int, spec: SqlSpec, catalog: Catalog, schema: str, tables: dict[str, TableInfo]) -> tuple[list[Issue], list[Issue]]`（错误码：`sync_sql_parse`、`sync_sql_multiple`、`sync_sql_not_dml`、`sync_sql_forbidden`（DDL / 事务 / COPY / 数据修改 CTE / `exp.Command`）、`sync_sql_writes_view`、`sync_sql_foreign_object`、`sync_sql_view_missing`、`sync_sql_view_column_missing`（`params.available`）、`sync_sql_delete_non_sys`、`sync_param_row_unavailable`、`sync_param_unknown`、`sync_param_type_unknown`；警告 `sync_sql_duplicate_risk`；`location` = `steps[i].sql.write` / `steps[i].sql.delete`，带 `line`、`column`）

- [ ] **Step 1: 写单元测试**

```python
@pytest.mark.parametrize("sql", ["DROP TABLE po_header", "INSERT INTO po_header(po_no) VALUES ('a'); DELETE FROM po_header",
                                 "INSERT INTO po_header(po_no) SELECT username FROM saiflow_v3.users"])
def test_forbidden_statements(sql):  # AC-FR-ENTRY-012-10
    errors, _ = validate_step_sql(0, SqlSpec(write=sql, delete=OK_DELETE), po_catalog(), "public", po_tables())
    assert errors and errors[0].location == "steps[0].sql.write" and errors[0].line == 1
def test_injection_text_is_only_a_parameter():  # AC-FR-ENTRY-012-11 渲染部分
    p = scan(PARAM_SQL)  # spec AC-11 的写入 SQL
    assert ":header" not in p.text and "%(p0)s" in p.text
    values = bind(p, po_context(po_no="x'); DROP TABLE po_header; --", order_date="15/03/2567"), revoke=False)
    assert values["p0"] == "x'); DROP TABLE po_header; --" and values["p1"] == date(2024, 3, 15)
def test_literals_with_percent_and_colon_are_untouched():  # Review Focus 3
    p = scan("UPDATE t SET a = '100%:x', b = $q$:y$q$, c = d::text -- :z\n WHERE e = :sys.job_id")
    assert [x.name for x in p.params] == ["sys.job_id"] and "'100%%:x'" in p.text
def test_row_param_rejected_with_hint(): ...  # ":row.sku" -> sync_param_row_unavailable
def test_delete_sql_only_sys(): ...           # delete 引用 header__po_no -> sync_sql_delete_non_sys
def test_unknown_view_column_lists_available(): ...
def test_writing_into_view_rejected(): ...
def test_duplicate_risk_warning(): ...        # 普通 INSERT 且 delete_before_write=False -> 警告
def test_design_sql_examples_valid(): ...     # design“方式二”两步 SQL 无错误
def test_used_views(): assert used_views(LINES_SQL, po_catalog()) == {"src_items__goods", "src_document"}
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_sqlmode.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

sqlglot 解析前先把占位符替换为同长度的合法标识符（如 `__p0__`），以便行列号与原文一致；`exp.Table` 判定规则按 design D6。

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/unit/sync -v`
Expected: PASS（含 Task 9 的 SQL 分支）。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/sqlmode.py services/api/app/sync/validate.py services/api/tests/unit/sync
git commit -m "[api] scan, bind and validate SQL step statements (FR-ENTRY-012)"
```

### Task 11: 预设草稿、示例 SQL 与建表建议

**Files:**
- Create: `services/api/app/sync/examples.py`
- Test: `services/api/tests/unit/sync/test_examples.py`

**Interfaces:**
- Consumes: Task 5 `TableInfo`；Task 6–10。
- Produces:
  - `PresetKind = Literal["HEADER","HEADER_LINES","LINES","BLANK"]`
  - `def preset(kind: PresetKind, mode: Literal["FIELDS","SQL"], catalog: Catalog, tables: dict[str, TableInfo], step_tables: list[str], detail_table: str | None) -> dict`（返回 `RuleConfig` 形状的 dict；关联列取目标表中名为 `saiflow_job_id` 或 `job_id` 的列，行号列取 `row_no`；列按名称自动匹配：目标列名等于字段 key、`分组_字段` 或明细列 key；`tenant_id` → `sys.tenant_id`、`official_at` → `sys.official_at`；写入方式 `REPLACE`）
  - `def auto_match(step: dict, catalog: Catalog, table: TableInfo) -> dict`（同上的匹配，只补未映射列）
  - `def example_sql(catalog: Catalog, table: TableInfo, detail_table: str | None) -> tuple[str, str]`（写入 + 删除；未对应列以 `-- 未对应：col1, col2` 注释列出；删除 SQL 为 `DELETE FROM <t> WHERE <link> = (SELECT sys__job_id FROM src_document)`）
  - `def ddl_suggestion(template_code: str, catalog: Catalog) -> str`（design D9 第 5 点的类型映射；表名 `<template_code>_header`、`<template_code>_<group>_<table>`，经 `pg_name`）

- [ ] **Step 1: 写单元测试**

```python
def test_header_lines_preset():  # AC-FR-ENTRY-012-14
    cfg = preset("HEADER_LINES", "FIELDS", po_catalog(), po_tables(), ["po_header", "po_lines"], "items.goods")
    s1, s2 = cfg["steps"]
    assert s1["grain"]["kind"] == "DOCUMENT" and s2["grain"] == {"kind": "LINE", "table": "items.goods", "skip_empty_rows": True, "require_column": None}
    assert s1["link_column"] == "saiflow_job_id" and s2["row_no_column"] == "row_no"
    assert {"column": "po_no"} .items() <= mapped(s1, "po_no").items() and mapped(s1, "po_no")["source"] == {"kind": "field", "path": "header.po_no"}
def test_auto_match_leaves_unmatched_unmapped(): ...  # AC-FR-ENTRY-012-06 的后端部分：erp_status 不出现
def test_example_sql_passes_validation():  # AC-FR-ENTRY-012-16 校验部分
    write, delete = example_sql(po_catalog(), po_tables()["po_lines"], "items.goods")
    errors, _ = validate_step_sql(0, SqlSpec(write=write, delete=delete), po_catalog(), "public", po_tables())
    assert errors == [] and "src_items__goods" in write
def test_example_sql_lists_unmatched_columns(): ...
def test_ddl_suggestion():  # AC-FR-ENTRY-012-17 生成部分
    ddl = ddl_suggestion("purchase_order", po_catalog())
    assert "saiflow_job_id text PRIMARY KEY" in ddl and "PRIMARY KEY (saiflow_job_id, row_no)" in ddl
    assert "grand_total numeric(18,2)" in ddl
def test_presets_validate_clean(): ...  # 四种预设 × 两种方式生成的草稿 validate_rule 无错误（BLANK 允许 0 步骤时返回空 steps，由界面要求添加）
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/unit/sync/test_examples.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/examples.py services/api/tests/unit/sync/test_examples.py
git commit -m "[api] generate sync presets, example SQL and DDL suggestions (FR-ENTRY-012)"
```

### Task 12: 确认与删除结果时登记同步

**Files:**
- Create: `services/api/app/services/sync_service.py`、`services/api/app/sync/jobdata.py`
- Modify: `services/api/app/services/review_service.py:62`（层级 0 分支）、`:353`（最终级通过分支）、`services/api/app/services/job_service.py:424`
- Test: `services/api/tests/integration/test_sync_registration.py`

**Interfaces:**
- Consumes: Task 3 模型；Task 6 `catalog_from_groups`、`JobContext`。
- Produces:
  - `async def on_official(db: AsyncSession, job: OcrJob) -> int`（返回登记条数；只在 `job.confirmed_version_id` 对应版本的 `mapping_id` 非空时匹配；规则条件见 design D2；最后 `SELECT pg_notify('saiflow_sync', '')`）
  - `async def on_results_deleted(db: AsyncSession, job: OcrJob) -> int`（按 `sync_states` 登记 `RESULT_DELETED`；须在 `delete(ResultVersion)` 之前调用）
  - `async def enqueue(db, job_id: str, tenant_id: int, rule: SyncRule, trigger: str, action: str | None = None) -> SyncEvent`（Task 15 / 19 复用）
  - `jobdata.py`: `async def load_context(db: AsyncSession, job_id: str, *, now: datetime) -> JobContext | None`（任务为 `CONFIRMED` 且有确认版本时返回；`groups` 取该版本 mapping 的 `template_version_id` 对应版本，而不是模板当前版本）；`async def load_identity(db, job_id) -> dict`（`REVOKE_SYS_VARS` 的值，供 `sync_states`）

- [ ] **Step 1: 写集成测试**

用 `review_helpers` 建组织、按 PO 模板识别并确认；规则直接用 ORM 插入。

```python
async def test_level0_confirm_registers_one_event(...): ...      # 1 条 PENDING/CONFIRM，rule_version 为空
async def test_level2_registers_only_after_final_approval(...):  # AC-FR-ENTRY-011-02 登记部分
    # 确认、一级通过后 sync_events 为 0；二级通过后为 1
async def test_generic_result_not_registered(...): ...           # AC-FR-ENTRY-011-04
async def test_paused_registered_disabled_not(...): ...          # AC-FR-ENTRY-011-03 登记部分
async def test_tenant_scoped_rule_only_matches_its_tenant(...): ...
async def test_registered_even_without_enabled_target(...): ...  # 同步库 DISABLED 仍登记
async def test_delete_results_registers_revoke_only_if_synced(...): ...  # 无 sync_states -> 0；有 -> 1 条 RESULT_DELETED
async def test_rollback_of_confirm_leaves_no_event(...): ...     # 事务回滚后 sync_events 为空
async def test_load_context_uses_confirmed_template_version(...): ...  # 模板升到 v2 后，v1 任务的 catalog 来自 v1
```
并运行现有 `test_review_confirm.py`、`test_reviews.py`、`test_results.py`。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_registration.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现并在三处调用**

在 `review_service.on_confirm` 的 `if level == 0:` 分支设置 `official_at` 后 `await sync_service.on_official(db, job)`；最终级通过分支同样；`job_service.delete_results` 在清空字段前调用 `on_results_deleted`。

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/integration/test_sync_registration.py tests/integration/test_review_confirm.py tests/integration/test_reviews.py tests/integration/test_results.py -v`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/services/sync_service.py services/api/app/sync/jobdata.py services/api/app/services/review_service.py services/api/app/services/job_service.py services/api/tests/integration/test_sync_registration.py
git commit -m "[api] register sync events when results become or stop being official (FR-ENTRY-011)"
```

### Task 13: 同步库执行器

**Files:**
- Create: `services/api/app/sync/executor.py`
- Test: `services/api/tests/integration/test_sync_executor.py`

**Interfaces:**
- Consumes: Task 5 `TableInfo`、`connect`；Task 7 `render_fields_step`；Task 8 视图；Task 10 `scan`、`bind`、`used_views`。
- Produces:
  - `@dataclass StepResult(key: str, deleted: int, written: int, sql: str | None = None, params: dict | None = None, preview_rows: list[dict] | None = None, views: list[dict] | None = None)`
  - `class StepFailure(Exception)`（`step, column, row_no, sqlstate, message`）
  - `async def write_job(conn: psycopg.AsyncConnection, config: RuleConfig, ctx: JobContext, tables: dict[str, TableInfo], schema: str, *, dry_run: bool = False) -> list[StepResult]`（一个事务：逆序删除 → 顺序写入；`dry_run=True` 时最后 `ROLLBACK` 并填充预览字段，每步最多 50 行）
  - `async def remove_job(conn, config: RuleConfig, identity: dict, tables, schema) -> list[StepResult]`（撤销与 PURGE 共用；FIELDS 步骤 `DELETE … WHERE link = %s`；SQL 步骤以 `revoke=True` 建 `src_document` 后执行删除 SQL）

- [ ] **Step 1: 写集成测试（用 `sync_conn` 建 design 中的 `po_header` / `po_lines`）**

```python
async def test_header_and_lines_written(...):     # AC-FR-ENTRY-012-02：po_header 1 行，po_lines 行号 1、2
async def test_second_step_failure_rolls_back(...):  # AC-FR-ENTRY-012-03：两表都无该任务的行，StepFailure.step == "lines"
async def test_upsert_keeps_downstream_column(...):  # AC-FR-ENTRY-012-07：erp_status 保持 "DONE"，po_no 变 "PO-0013"
async def test_upsert_lines_deletes_extra_rows(...): # 3 行改 2 行后只剩 2 行
async def test_sql_param_injection_saved_verbatim(...):  # AC-FR-ENTRY-012-11：po_no 原样，表存在
async def test_sql_detail_view(...):               # AC-FR-ENTRY-012-12：2 行，qty == 1200
async def test_sql_header_view_and_no_src_objects_left(...):  # AC-FR-ENTRY-012-13
    # 之后 select count(*) from pg_class where relname like 'src\_%' and relpersistence <> 't' == 0，且新连接中看不到任何 src_ 表
async def test_remove_job_sql_and_fields(...):     # 两种方式删除后无该任务的行
async def test_dry_run_rolls_back(...):            # 返回 written 1 / 2，目标表行数不变
async def test_empty_detail_table_writes_header_only(...):  # Review Focus 5
async def test_dropped_target_column_fails_cleanly(...):    # Review Focus 2：StepFailure.column == "vendor"，sqlstate == "42703"
async def test_missing_source_into_not_null_column_fails_with_column(...):  # Review Focus 1：sqlstate "23502"
async def test_statement_timeout_applies(...):     # SQL 步骤 pg_sleep 超过语句超时 -> sqlstate "57014"
```
`pg_sleep` 用于超时测试时需要放宽 sqlglot 校验，测试直接调用 `write_job`（不经校验）。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_executor.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

写入用 `cursor.executemany`（行数为 0 时跳过）；SQL 步骤先为 `used_views` 建临时表并 `executemany` 填充，再执行绑定后的语句；`StepFailure` 从 `psycopg.Error.diag`（`sqlstate`、`column_name`）取值，消息截断到 1000 字符。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/executor.py services/api/tests/integration/test_sync_executor.py
git commit -m "[api] execute sync steps in one target transaction (FR-ENTRY-011, FR-ENTRY-012)"
```

### Task 14: 同步进程：取事件、对账、合并、PURGE 与 CLI

**Files:**
- Create: `services/api/app/sync/worker.py`
- Modify: `services/api/app/cli.py`（新增 `sync-worker-run-once`、`sync-worker-loop`，写法同 `_ocr_worker`）
- Test: `services/api/tests/integration/test_sync_worker.py`、`services/api/tests/unit/test_cli_sync_worker.py`
- Modify: `docs/30-design/Architecture.md`

**Interfaces:**
- Consumes: Task 4 `load_runtime`；Task 5 `connect`、`CatalogCache`、`read_tables`；Task 12 `load_context`、`load_identity`；Task 13 `write_job`、`remove_job`。
- Produces:
  - `class TargetPool`（`async def get(target: SyncTarget, rt) -> psycopg.AsyncConnection`，`revision` 变化、停用或连接断开时重建；`async def close_all()`）
  - `async def run_once(sessionmaker, settings: Settings, pool: TargetPool, *, now: Callable[[], datetime] = utcnow) -> int`（返回处理的事件数；总开关关闭返回 0）
  - `async def loop(sessionmaker, settings, stop: asyncio.Event) -> None`（asyncpg 连接 `LISTEN saiflow_sync`；收到通知或 `poll_seconds` 到期即 `run_once`）
  - `async def process_pair(…)` 内部函数，不对外。

- [ ] **Step 1: 写集成测试**

每个测试：建同步库行（指向 `SYNC_DB`）、规则、确认任务，然后 `await run_once(...)`。

```python
async def test_confirm_writes_within_one_pass(...):   # AC-FR-ENTRY-011-01：一次 run_once 后有行，记录 SUCCEEDED/WRITE，sync_states 存在
async def test_two_targets_each_written(...):         # AC-FR-ENTRY-010-03：A、B 各一份，两条记录
async def test_master_switch_off_keeps_pending(...):  # AC-FR-ENTRY-010-05
async def test_disabled_target_keeps_pending_then_writes(...):  # AC-FR-ENTRY-010-10 处理部分
async def test_reconfirm_replaces_lines(...):         # AC-FR-ENTRY-011-05：3 行 -> 2 行
async def test_delete_results_revokes(...):           # AC-FR-ENTRY-011-06：两表都无 J 的行，记录 REVOKE/SUCCEEDED
async def test_revoke_keep_leaves_rows(...):          # revoke=KEEP：行保留，sync_states 删除
async def test_confirm_then_delete_before_worker_runs(...):  # Review Focus 4：action NONE + “已合并”，同步库无行
async def test_purge_deletes_rows_then_records(...):  # PURGE：同步库无行，该对 id ≤ PURGE 的记录与 sync_states 都没了
async def test_purge_is_a_barrier(...):               # PURGE 之后登记的 CONFIRM 不被合并，仍会写入
async def test_registered_before_target_exists_is_processed_later(...):
async def test_crash_after_target_commit_is_idempotent(...):  # monkeypatch 业务库更新抛异常 -> 再次 run_once 结果相同
async def test_backfill_events_after_confirm_events(...):    # 同一轮 BACKFILL 排在 CONFIRM 之后
async def test_target_revision_change_rebuilds_connection(...):
```
CLI 单元测试：`build_parser().parse_args(["sync-worker-loop"])` 可解析；`main(["sync-worker-run-once"])` 在打桩 `run_once` 下返回 0 并打印 `sync worker: processed N`。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_worker.py tests/unit/test_cli_sync_worker.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

取事件 SQL 按 design D4（`ORDER BY (trigger = 'BACKFILL'), id LIMIT 100 FOR UPDATE SKIP LOCKED`）；按 `(job_id, rule_id)` 分组，组内按 id 处理到下一个 PURGE 为止并合并；对账与 PURGE 按 design D3；业务库更新与同步库提交分离，先提交同步库。`step_rows` 写 `{key: {deleted, written}}`，`duration_ms` 为单对耗时。同时更新 `Architecture.md`（`saiflow-be-sync`、多同步库、数据流、口令存放与 ADR-011 链接、版本历史）。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/worker.py services/api/app/cli.py services/api/tests docs/30-design/Architecture.md
git commit -m "[api] add the sync worker with reconcile, merge and purge (FR-ENTRY-011)"
```

### Task 15: 重试、失败终态、错误脱敏与连接状态

**Files:**
- Modify: `services/api/app/sync/worker.py`
- Test: `services/api/tests/integration/test_sync_retry.py`、`services/api/tests/unit/sync/test_error_scrub.py`

**Interfaces:**
- Consumes: Task 4 `retry_delay`；Task 13 `StepFailure`；Task 7 `RenderError`。
- Produces:
  - `def error_record(exc: BaseException, target: SyncTarget, password: str | None) -> dict`（`{step, column?, row_no?, sqlstate?, message}`；`message` 去掉口令、`host`、`hostaddr`、`user=`、`password=`、`postgresql://…` 片段，截断到 1000 字符）
  - 事件失败：`attempts += 1`；`attempts <= max_retries` → `RETRYING`、`next_attempt_at = now + retry_delay(rt, attempts)`；否则 `FAILED`、`finished_at = now`。
  - `async def record_check(db, target_id: int, ok: bool, now: datetime) -> None`（同一同步库每分钟最多写一次 `last_check`）

- [ ] **Step 1: 写测试**

```python
def test_scrub_removes_password_and_host():
    rec = error_record(psycopg.OperationalError('connection to server at "10.0.0.5", port 5432 failed: FATAL: password authentication failed for user "w" password=s3cret'), target, "s3cret")
    assert "s3cret" not in json.dumps(rec) and "10.0.0.5" not in rec["message"]
async def test_unavailable_target_retries_others_succeed(...):  # AC-FR-ENTRY-011-07：A 指向不可达端口 -> RETRYING；B SUCCEEDED；A 修好后推进时间再 run_once -> SUCCEEDED
async def test_retries_exhausted_marks_failed(...):  # AC-FR-ENTRY-011-08：max_retries=8，9 次失败后 FAILED，不再被取到
async def test_paused_rule_resumes(...):            # AC-FR-ENTRY-011-03：暂停时不处理，恢复后写入；停用规则无记录
async def test_record_delete_target_down_keeps_records(...):  # AC-FR-ENTRY-011-12 的进程部分：PURGE 失败 -> RETRYING，记录与行都在；恢复后成功
async def test_no_records_are_auto_deleted(...):    # 多轮之后 SUCCEEDED 记录仍在
async def test_last_check_throttled(...):           # 一分钟内两次失败只写一次
```
时间通过 `run_once(now=…)` 注入。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_retry.py tests/unit/sync/test_error_scrub.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/sync/worker.py services/api/tests
git commit -m "[api] retry failed syncs with backoff and scrub errors (FR-ENTRY-011)"
```

### Task 16: 管理接口：同步库与运行设置

**Files:**
- Create: `services/api/app/schemas/sync.py`、`services/api/app/routers/admin_sync.py`
- Modify: `services/api/app/main.py`（`include_router(admin_sync.router)`）
- Test: `services/api/tests/integration/test_sync_api_targets.py`

**Interfaces:**
- Consumes: Task 4、Task 5。
- Produces（`router = APIRouter(prefix="/api/v1/admin/sync", tags=["admin"], dependencies=[Depends(require_csrf_header)])`，每个处理函数依赖 `get_admin`；`operation_id` 前缀 `adminSync`）:
  - `GET /targets` → `SyncTargetsOut{items: list[SyncTargetOut]}`（`SyncTargetOut` 含 `rule_count`、`last_check`、`password_configured`，无口令字段）
  - `GET /targets/defaults` → `SyncTargetDefaultsOut`
  - `POST /targets/test`（`SyncTargetIn` + 可选 `id`）→ `SyncCheckOut{ok, items, server_version, current_user}`
  - `POST /targets` → 201 `SyncTargetOut`；`GET /targets/{id}`；`PUT /targets/{id}`（`SyncTargetIn` 含 `revision`）；`POST /targets/{id}/status`（`{status, revision}`）；`DELETE /targets/{id}` → 204
  - `GET /settings/runtime` → `RuntimeSettings`；`PUT /settings/runtime`（带 `revision`）→ `RuntimeSettings`
  - `SyncTargetIn.password: str | None`（`None` 或空串 = 沿用），`ssl_mode: Literal["disable","require","verify-full"]`，`schema` 默认 `"public"`，`port` 1–65535。

- [ ] **Step 1: 写接口测试**

```python
async def test_add_default_target_flow(api, admin_login, sync_db): ...  # AC-FR-ENTRY-010-02
    # GET defaults 预填 -> POST test ok -> POST 201 -> GET 返回 password_configured True 且 JSON 中不含 "local-sync"
async def test_rejected_target_422_keeps_saved(...): ...  # AC-FR-ENTRY-010-04（业务库名）
async def test_disable_enable_and_delete_in_use_409(...): ...  # AC-FR-ENTRY-010-10 接口部分
async def test_runtime_validation_422(...): ...  # AC-FR-ENTRY-010-06：40/30 -> 422，GET 仍为默认值
async def test_runtime_revision_conflict_409(...): ...
async def test_missing_key_returns_503(...): ...  # DATA_SOURCE_KEY 未配置
async def test_every_sync_endpoint_requires_admin(api, line, mail):  # AC-FR-ENTRY-010-08
    await login(api, line, "U-owner")  # 组织 owner 用户会话
    for method, path in all_sync_routes(api.app):  # 从 app.routes 中枚举 /api/v1/admin/sync 前缀
        assert (await api.request(method, fill(path), headers=CSRF, json={})).status_code == 401
async def test_audit_written_for_target_and_runtime(...): ...  # 操作日志 action 为 sync.target.save、sync.runtime.save
```
`all_sync_routes` 枚举路由保证后续任务新增的接口也被该测试覆盖（Task 17–19 完成后重新运行）。

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_targets.py -v`
Expected: FAIL（404）。

- [ ] **Step 3: 实现 router 与 schemas**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/schemas/sync.py services/api/app/routers/admin_sync.py services/api/app/main.py services/api/tests/integration/test_sync_api_targets.py
git commit -m "[api] add admin APIs for sync targets and runtime settings (FR-ENTRY-010)"
```

### Task 17: 管理接口：规则、来源、样例、预设、校验与预览

**Files:**
- Create: `services/api/app/services/sync_rule_service.py`
- Modify: `services/api/app/schemas/sync.py`、`services/api/app/routers/admin_sync.py`
- Test: `services/api/tests/integration/test_sync_api_rules.py`

**Interfaces:**
- Consumes: Task 5 `read_tables` / `CatalogCache`；Task 6–11；Task 12 `load_context`。
- Produces（接口路径见 design D7）:
  - `GET /targets/{id}/tables` → `{items: [{name, column_count}]}`；`GET /targets/{id}/tables/{name}` → `TableInfoOut{name, columns: [{name, data_type, char_max, precision, scale, nullable, has_default}], uniques: [[str]]}`
  - `GET /templates/{id}/sources` → `{fields: [...], tables: [...], sys: [...], views: [{name, columns: [{name, type, source}]}]}`（模板当前版本）
  - `GET /templates/{id}/sample-jobs` → 最近 50 份 `{job_id, file_name, tenant_name, official_at, template_version}`；`GET /templates/{id}/sample-jobs/{job_id}` → `{values: {"分组.字段": 值, "分组.表": [行]}, sys: {...}, views: [{name, columns, rows}]}`（任务须为该模板的正式业务数据，否则 404）
  - `GET /templates/{id}/ddl-suggestion` → `{sql: str}`
  - `POST /rules/presets`（`{target_id, template_id, preset, mode, step_tables, detail_table}`）→ `{config}`；`POST /rules/sql-example`（`{target_id, template_id, table, detail_table}`）→ `{write, delete}`
  - `POST /rules/validate`（`{target_id, template_id, config}`）→ `ValidationOut{errors, warnings}`（始终 200）
  - `POST /rules/preview`（`{template_id, config, job_id, step_key, table_columns}`）→ `{steps: [{key, rows: [[CellPreviewOut]]}]}`（不连接同步库；表结构由前端传入已读取的 `TableInfoOut`）
  - `GET /rules`、`POST /rules` → 201、`GET /rules/{id}`、`PUT /rules/{id}`（带 `revision`）、`POST /rules/{id}/copy`（`{name, target_id?}`）、`POST /rules/{id}/status`（`{status, revision}`）、`GET /rules/{id}/versions`
  - 服务：`create_rule`/`update_rule` 先 `validate_rule`，有错误 → `issues_error`；成功则 `version += 1`、写 `SyncRuleVersion` 快照与操作日志 `sync.rule.save`；`target_id` 在 PUT 中出现且不同 → 422 `sync_rule_target_immutable`；没有 ENABLED 同步库时 `POST /rules` 与 `/rules/presets` → 409 `sync_no_target`。
  - `SyncRuleOut` 含 `last_success_at`、`last_failure_at`、`failed_count`、`step_count`。

- [ ] **Step 1: 写接口测试**

```python
async def test_create_two_step_rule_version_1(...):  # AC-FR-ENTRY-010-07：version 1，status ACTIVE，操作日志 1 条
async def test_concurrent_edit_conflict(...):        # AC-FR-ENTRY-010-09：第二人 409；后续事件 rule_version == 2（结合 run_once）
async def test_header_lines_preset_api(...):         # AC-FR-ENTRY-012-14
async def test_preview_shows_raw_and_value(...):     # AC-FR-ENTRY-012-15：raw "฿1,234.505" value "1234.51"；改为 integer 列时 error 非空
async def test_ddl_suggestion_creates_nothing(...):  # AC-FR-ENTRY-012-17：返回含 saiflow_job_id；同步库 information_schema.tables 数量不变
async def test_upsert_without_unique_422_fix(...):   # AC-FR-ENTRY-012-18
async def test_invalid_mapping_422_rule_unchanged(...):  # AC-FR-ENTRY-012-05 接口部分
async def test_no_enabled_target_409(...):
async def test_copy_to_other_target(...):            # 复制得到新规则，target_id 为新库，version 1
async def test_target_id_immutable(...):
async def test_sample_job_values_and_views(...):     # views 中 src_document 一行
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_rules.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现服务与路由**

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_rules.py tests/integration/test_sync_api_targets.py -v`
Expected: PASS（401 枚举测试包含新路由）。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/services/sync_rule_service.py services/api/app/schemas/sync.py services/api/app/routers/admin_sync.py services/api/tests/integration/test_sync_api_rules.py
git commit -m "[api] add admin APIs for sync rules with presets, validation and preview (FR-ENTRY-010, FR-ENTRY-012)"
```

### Task 18: 管理接口：试运行

**Files:**
- Modify: `services/api/app/services/sync_rule_service.py`、`services/api/app/schemas/sync.py`、`services/api/app/routers/admin_sync.py`
- Test: `services/api/tests/integration/test_sync_api_dry_run.py`

**Interfaces:**
- Consumes: Task 13 `write_job(dry_run=True)`、Task 5 `connect`、Task 12 `load_context`。
- Produces: `POST /rules/dry-run`（`{target_id, template_id, config, job_id}`）→ `DryRunOut{ok: bool, steps: [{key, deleted, written, sql, params, rows, views}], error: {step, column, row_no, sqlstate, message} | None}`；模块级 `asyncio.Semaphore(2)`；所选同步库停用 → 409 `sync_target_disabled`；草稿有校验错误 → 422；任务不是该模板的正式业务数据 → 404。

- [ ] **Step 1: 写接口测试**

```python
async def test_dry_run_two_steps_rolls_back(...):  # AC-FR-ENTRY-011-13：written 1 与 2；目标表行数不变；sync_events 数不变
async def test_dry_run_shows_constraint_error(...):  # AC-FR-ENTRY-011-14：ok False，error.step 与 sqlstate "23502"
async def test_example_sql_dry_run_succeeds(...):    # AC-FR-ENTRY-012-16 试运行部分：sql-example 结果直接试运行 ok
async def test_dry_run_disabled_target_409(...):
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_dry_run.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add services/api/app/services/sync_rule_service.py services/api/app/schemas/sync.py services/api/app/routers/admin_sync.py services/api/tests/integration/test_sync_api_dry_run.py
git commit -m "[api] dry-run sync rules against the target and roll back (FR-ENTRY-011)"
```

### Task 19: 管理接口：同步记录、删除、重试、补数、概览与契约生成

**Files:**
- Create: `services/api/app/services/sync_event_service.py`
- Modify: `services/api/app/schemas/sync.py`、`services/api/app/routers/admin_sync.py`
- Test: `services/api/tests/integration/test_sync_api_events.py`
- Modify: `packages/api-client/src/generated/schema.ts`（生成）、`docs/30-design/openapi.json`（生成）、`docs/30-design/API-Spec.md`、`openspec/changes/result-sync-db/design.md`（D7 健康信息一行改为 `/admin/sync/overview`）

**Interfaces:**
- Consumes: Task 12 `enqueue`；Task 4 `load_runtime`。
- Produces:
  - `GET /events`（查询参数 `target_id, rule_id, status, job_id, tenant_id, created_from, created_to, page, page_size≤100`）→ `{items: [SyncEventOut], total}`（`SyncEventOut` 含 `rule_name`、`target_name`、`tenant_name`）
  - `POST /events/retry`（`{ids: list[int] ≤500}`）→ `{retried: int}`：只处理 FAILED，新插入 `trigger=RETRY` 事件，原记录不变；写操作日志 `sync.events.retry`
  - `POST /events/delete`（`{ids?: list[int], filter?: {target_id?, rule_id?, status: "SUCCEEDED"|"FAILED"|"FINISHED", before: date}, preview: bool}`，二者恰好其一）→ `preview=True`：200 `{records, jobs, targets: [{id, name, jobs}]}`；否则 202 `{records, jobs, purge_event_ids}`；范围内存在 PENDING/RETRYING → 409 `sync_events_busy`；写操作日志 `sync.events.delete`
  - `POST /rules/{id}/backfill`（`{date_from, date_to}`，按 `official_at` 的 Asia/Bangkok 日期，含两端）→ `{registered}`；天数 > `backfill_max_days` 或任务数 > `backfill_max_jobs` → 422 `sync_backfill_too_large`；同步库停用 → 409
  - `GET /overview` → `{enabled, failed: int, total_records: int, targets: [{id, name, status, last_check}]}`

- [ ] **Step 1: 写接口测试**

```python
async def test_query_failed_by_rule(...):            # AC-FR-ENTRY-011-09：2 条，各带 last_error 与 rule_version
async def test_delete_by_filter_300(...):            # AC-FR-ENTRY-011-10：preview {records 300, jobs 300}；执行后 run_once，同步库无这 300 个任务的行，2 条失败记录保留，操作日志 +1
async def test_delete_with_retrying_409(...):        # AC-FR-ENTRY-011-11：记录与同步库数据都在
async def test_delete_then_backfill_restores(...):   # AC-FR-ENTRY-011-17：任务仍 CONFIRMED；补数后行重新出现
async def test_retry_failed_record(...):             # AC-FR-ENTRY-011-15：修复后重试成功，操作日志 sync.events.retry
async def test_backfill_limits(...):                 # AC-FR-ENTRY-011-16：11-01..11-10 登记 40；11-01..12-15 -> 422
async def test_overview_failed_count(...):           # AC-FR-ENTRY-011-08 的计数部分：failed == 1
async def test_purge_failure_visible_and_retryable(...):  # AC-FR-ENTRY-011-12 接口部分：PURGE 记录 RETRYING 带 last_error；再次删除请求 409（处理中），恢复后自动完成
```

- [ ] **Step 2: 运行，确认失败**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_events.py -v`
Expected: FAIL。

- [ ] **Step 3: 实现**

删除：一个事务内求出 `(job_id, rule_id)` 对，`SELECT … FOR UPDATE` 该对全部事件后检查状态，为每对 `enqueue(trigger="RECORD_DELETE", action="PURGE")`，最后 `pg_notify`。

- [ ] **Step 4: 运行，确认通过**

Run: `cd services/api && uv run pytest tests/integration/test_sync_api_events.py tests/integration/test_sync_api_targets.py -v`
Expected: PASS。

- [ ] **Step 5: 生成契约并检查**

Run: `pnpm --filter @saiflow/api-client generate && pnpm --filter @saiflow/api-client lint && bash scripts/tests/check-generated-clean.test.sh`
Expected: 生成成功，类型检查通过；随后更新 `API-Spec.md`（`/api/v1/admin/sync/*` 一览与错误码）与 design D7 健康信息一行。

- [ ] **Step 6: Commit**

```bash
git add services/api packages/api-client/src/generated docs/30-design/openapi.json docs/30-design/API-Spec.md openspec/changes/result-sync-db/design.md
git commit -m "[api] add sync record query, purge, retry, backfill and overview APIs (FR-ENTRY-011)"
```

### Task 20: web-admin 数据同步菜单、同步库与运行设置页

**Files:**
- Create: `apps/web-admin/src/services/sync.ts`、`apps/web-admin/src/i18n/sync.zh.ts`、`apps/web-admin/src/i18n/sync.en.ts`、`apps/web-admin/src/pages/sync/SyncTargetsPage.tsx`、`apps/web-admin/src/pages/sync/SyncSettingsPage.tsx`、`apps/web-admin/src/pages/sync/issues.ts`
- Modify: `apps/web-admin/src/i18n/zh.ts`、`en.ts`（展开 `syncZh` / `syncEn`）、`apps/web-admin/src/App.tsx`、`apps/web-admin/src/layout/AdminLayout.tsx`
- Test: `apps/web-admin/src/pages/sync/targets.test.tsx`

**Interfaces:**
- Consumes: Task 16 接口（生成的类型）。
- Produces:
  - `services/sync.ts`：`syncApi` 对象，每个后端接口一个函数，命名 `listTargets / targetDefaults / testTarget / saveTarget / setTargetStatus / deleteTarget / getRuntime / saveRuntime / listTables / getTable / templateSources / sampleJobs / sampleJob / ddlSuggestion / presets / sqlExample / validateRule / previewRule / dryRun / listRules / getRule / saveRule / copyRule / setRuleStatus / ruleVersions / backfill / listEvents / retryEvents / deleteEvents / overview`，全部经 `call(api.X(...))`。
  - `issues.ts`：`issueText(t: T, issue: Issue): {message: string, fix?: string}`（优先 `sync.issue.<code>` 文案）。
  - 路由：`/sync/targets`、`/sync/settings`、`/sync/rules`、`/sync/rules/new`、`/sync/rules/:id`、`/sync/events`；菜单组 `nav.sync`（“数据同步”）。

- [ ] **Step 1: 写页面测试（沿用 `test/admin.tsx` 的 `signedIn` / `renderAt` 与 `mockApi.json`）**

```tsx
it("adds the default sync target after a passing test (AC-FR-ENTRY-010-02)", async () => {
  // GET defaults 预填 host/database/username；点击“Test connection” -> 7 项检查逐项显示通过；“Save”在测试通过前禁用
  // 保存后列表出现该行；再次打开时口令框占位为 "Set — leave blank to keep"
});
it("shows each failed check with its fix on 422", ...);   // AC-FR-ENTRY-010-04 界面部分
it("explains why a referenced target cannot be deleted (409)", ...);  // 列出规则名
it("empty state offers the default target and the deployment doc link", ...);
it("runtime settings show range, default and help; 422 keeps values; restore defaults", ...);  // AC-FR-ENTRY-010-06 界面部分
```

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm --filter @saiflow/web-admin test -- src/pages/sync/targets.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现页面与文案**

每个表单项用 `Form.Item` 的 `extra` 显示 i18n 说明与示例（如 schema：“目标表所在的 schema，一般为 public”）；文案中英文齐全，`i18n.test.ts` 的键一致性检查要通过。

- [ ] **Step 4: 运行，确认通过**

Run: `pnpm --filter @saiflow/web-admin test && pnpm --filter @saiflow/web-admin lint`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/src
git commit -m "[web-admin] add sync targets and runtime settings pages (FR-ENTRY-010)"
```

### Task 21: web-admin 规则列表

**Files:**
- Create: `apps/web-admin/src/pages/sync/SyncRulesPage.tsx`、`apps/web-admin/src/pages/sync/BackfillDialog.tsx`
- Test: `apps/web-admin/src/pages/sync/rules.test.tsx`

**Interfaces:**
- Consumes: Task 20 `syncApi`。
- Produces: `BackfillDialog({ruleId, maxDays, onDone})`（日期范围选择器标注“最多 {maxDays} 天”）。

- [ ] **Step 1: 写页面测试**

```tsx
it("lists rules with target, template, tenant, steps, status, version, last success/failure and failures", ...);
it("pause, resume and disable send the current revision", ...);
it("copy can switch the target", ...);
it("backfill rejects a range above the limit with the server message", ...);  // 422 文案
it("shows versions", ...);
```

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm --filter @saiflow/web-admin test -- src/pages/sync/rules.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/src/pages/sync
git commit -m "[web-admin] add the sync rule list with backfill (FR-ENTRY-010, FR-ENTRY-011)"
```

### Task 22: web-admin 新建规则向导与建表建议

**Files:**
- Create: `apps/web-admin/src/pages/sync/RuleWizard.tsx`、`apps/web-admin/src/pages/sync/DdlDialog.tsx`
- Test: `apps/web-admin/src/pages/sync/wizard.test.tsx`

**Interfaces:**
- Consumes: Task 20 `syncApi`；Task 23 `StepEditor`（向导第 3 步；本任务先放占位组件 `StepEditor` 的最小导出，Task 23 替换为完整实现）；Task 25 `DryRunPanel`（第 4 步，同样先放最小导出）。
- Produces: `RuleWizard({ruleId?: number})`；编辑已有规则时直接进入第 3 步。第 5 步检查清单四项：同步库连接正常（`last_check.ok`）、目标表存在、不可空列都已映射（无 `sync_not_null_unmapped` 警告）、最近一次修改后已试运行成功；未完成项为警告，不阻止“保存并启用”/“保存为暂停”。

- [ ] **Step 1: 写页面测试**

```tsx
it("header + lines preset fills two steps with matched columns (AC-FR-ENTRY-012-14)", async () => {
  // 第 1 步选同步库与 Purchase Order（右侧显示表头字段与明细表）；第 2 步选“Header + lines”、字段映射、po_header / po_lines
  // 断言调用 POST /rules/presets 的请求体，并在第 3 步看到两个步骤卡片标题“Step 1 · … → po_header · One row per document”
});
it("DDL suggestion dialog shows copyable SQL and says it is never executed (AC-FR-ENTRY-012-17)", ...);
it("no enabled target -> 409 message with a link to add one", ...);
it("save checklist warns but still saves as paused", ...);
```

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm --filter @saiflow/web-admin test -- src/pages/sync/wizard.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现（Ant Design `Steps`；预设用带示意图的 `Card`）**

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/src/pages/sync
git commit -m "[web-admin] add the sync rule wizard and DDL suggestion (FR-ENTRY-012)"
```

### Task 23: web-admin 步骤编辑器与字段映射表格

**Files:**
- Create: `apps/web-admin/src/pages/sync/StepEditor.tsx`、`apps/web-admin/src/pages/sync/FieldMappingTable.tsx`
- Test: `apps/web-admin/src/pages/sync/mapping.test.tsx`

**Interfaces:**
- Consumes: Task 20 `syncApi`、`issueText`。
- Produces:
  - `StepEditor({config, onChange, targetId, templateId, issues})`：顶部样例任务选择器（最近 50 份或输入任务 ID）；步骤卡片可新增 / 删除，排序用卡片的“上移 / 下移”按钮与原生 HTML5 拖动（测试只用按钮）；每张卡片按 `mode` 渲染 `FieldMappingTable` 或 `SqlStepEditor`（Task 24）。
  - `FieldMappingTable({step, table: TableInfoOut, sources, sample, onChange})`：列“目标列 | 来源 | 样例原值 | 转换 | 预览值 | 默认值 | 转换失败”；预览值防抖 300 ms 调用 `previewRule`；“按名称自动匹配”在前端执行与后端 `auto_match` 相同的规则（目标列名 = 字段 key、`分组_字段` 或明细列 key）。

- [ ] **Step 1: 写页面测试**

```tsx
it("auto-match fills only same-name columns and nothing is saved yet (AC-FR-ENTRY-012-06)", ...);
it("shows raw ฿1,234.505 and preview 1234.51; integer column shows the failure reason (AC-FR-ENTRY-012-15)", ...);
it("concat parts show the live joined value", ...);
it("transform menu recommends number cleanup for numeric columns with an example", ...);
it("required unmapped columns are highlighted; only-mapped filter hides the rest", ...);
it("upsert without unique shows the ALTER TABLE fix from the server (AC-FR-ENTRY-012-18)", ...);
it("steps can be added, removed and reordered", ...);
it("saving a valid two-step rule succeeds", ...);
```

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm --filter @saiflow/web-admin test -- src/pages/sync/mapping.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现**

来源用 `Cascader`（表头字段 / 明细列 / 系统变量 / 常量 / 拼接），每项显示名称、key 与样例值；转换为可排序 `Tag`，“+ 转换”菜单每项带一句说明与例子（文案来自 i18n）。

- [ ] **Step 4: 运行，确认通过**

Run: 同 Step 2
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/src/pages/sync
git commit -m "[web-admin] add the step editor and field mapping table with live preview (FR-ENTRY-012)"
```

### Task 24: web-admin SQL 步骤编辑器

**Files:**
- Modify: `apps/web-admin/package.json`（新增依赖 `@uiw/react-codemirror`、`@codemirror/lang-sql`）、`pnpm-lock.yaml`
- Create: `apps/web-admin/src/pages/sync/SqlStepEditor.tsx`
- Test: `apps/web-admin/src/pages/sync/sql-editor.test.tsx`

**Interfaces:**
- Consumes: Task 20 `syncApi.sqlExample / validateRule / sampleJob`。
- Produces: `SqlStepEditor({step, views, sample, onChange, issues})`：写入 / 删除两个编辑器（行号、PostgreSQL 高亮）；左侧内置视图面板（列、类型、样例值，“查看样例数据”，点击列名插入到光标处）；“生成示例 SQL”；片段菜单（写入表头、写入明细、按键更新、删除）；防抖 500 ms 调用 `validateRule`，错误按 `line`/`column` 标在编辑器并在下方列出 `message` 与 `fix`；“写入前先执行删除 SQL”开关与说明。

- [ ] **Step 1: 写页面测试**

```tsx
it("generate example SQL fills write and delete and validation passes (AC-FR-ENTRY-012-16)", ...);
it("clicking a view column inserts it", ...);
it("server error is shown at line and column with its fix", ...);  // AC-FR-ENTRY-012-10 界面部分
it("the delete-before-write switch explains both choices", ...);
```
CodeMirror 在 jsdom 中通过其 `contenteditable` 的 `aria-label`（“Write SQL” / “Delete SQL”）读取与输入。

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm install && pnpm --filter @saiflow/web-admin test -- src/pages/sync/sql-editor.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: `pnpm --filter @saiflow/web-admin test && pnpm --filter @saiflow/web-admin build`
Expected: PASS；构建成功。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/package.json pnpm-lock.yaml apps/web-admin/src/pages/sync
git commit -m "[web-admin] add the SQL step editor with built-in views and live validation (FR-ENTRY-012)"
```

### Task 25: web-admin 试运行面板、同步记录页与健康页

**Files:**
- Create: `apps/web-admin/src/pages/sync/DryRunPanel.tsx`、`apps/web-admin/src/pages/sync/SyncEventsPage.tsx`
- Modify: `apps/web-admin/src/pages/HealthPage.tsx`
- Test: `apps/web-admin/src/pages/sync/events.test.tsx`、`apps/web-admin/src/pages/HealthPage.test.tsx`

**Interfaces:**
- Consumes: Task 18 / 19 接口。
- Produces:
  - `DryRunPanel({draft, targetId, templateId, onLocate: (location: string) => void})`：按步骤显示行表格或 SQL + 参数 + 视图内容与影响行数；失败时“跳到出错位置”调用 `onLocate`。
  - `SyncEventsPage`：筛选（同步库、规则、状态、任务 ID、租户、时间）、多选、详情抽屉（每步行数、错误的步骤 / 列 / 行号 / 原值 / SQLSTATE）、重试、删除选中、按条件删除；删除对话框先调用 `preview: true` 显示 design D9 第 6 点的文案，确认后每 2 秒轮询 `purge_event_ids` 直到全部成功或出现失败项。
  - 健康页增加“数据同步”卡片：总开关、失败数、各同步库连接状态（来自 `/overview`）。

- [ ] **Step 1: 写页面测试**

```tsx
it("dry run shows step 1 wrote 1 row and step 2 wrote 2 rows (AC-FR-ENTRY-011-13)", ...);
it("dry run error locates the step (AC-FR-ENTRY-011-14)", ...);
it("filters failed records of a rule and shows last error and rule version (AC-FR-ENTRY-011-09)", ...);
it("delete by filter shows 300 records / 300 jobs and the impact text, then progress (AC-FR-ENTRY-011-10)", ...);
it("delete with a retrying record shows the 409 message (AC-FR-ENTRY-011-11)", ...);
it("a failed purge shows its reason and a retry-delete action (AC-FR-ENTRY-011-12)", ...);
it("health page shows sync failures and target status", ...);
```

- [ ] **Step 2: 运行，确认失败**

Run: `pnpm --filter @saiflow/web-admin test -- src/pages/sync/events.test.tsx src/pages/HealthPage.test.tsx`
Expected: FAIL。

- [ ] **Step 3: 实现**

- [ ] **Step 4: 运行，确认通过**

Run: `pnpm --filter @saiflow/web-admin test && pnpm --filter @saiflow/web-admin lint && pnpm --filter @saiflow/web-admin build`
Expected: PASS。

- [ ] **Step 5: Commit**

```bash
git add apps/web-admin/src
git commit -m "[web-admin] add dry run, sync records and sync health (FR-ENTRY-011)"
```

### Task 26: 浏览器走查

**Files:**
- 截图：`./temp/result-sync-db/screens/*.png`

- [ ] **Step 1: 启动本地后端（测试库 + 同步库）、`saiflow-be-sync`（`uv run python -m app.cli sync-worker-loop`）与 web-admin dev server**

- [ ] **Step 2: 用 browser-use 走完：添加默认同步库 → 向导选“表头 + 明细”新建字段映射规则 → 试运行 → 在 web-pc 或接口确认一份 PO 结果 → 记录成功且同步库有行 → 新建 SQL 规则并生成示例 SQL → 试运行 → 删除记录且同步库中的行被删除；每步截图**

Expected: 每步与 spec 描述一致；控制台无错误。发现的问题回到对应任务修复并补测试。

- [ ] **Step 3: 把走查结果（步骤、截图路径、发现与修复）写入 `openspec/changes/result-sync-db/verification.md` 的“浏览器走查”节**

### Task 27: 端到端验证与需求索引收尾

**Files:**
- Create/Modify: `openspec/changes/result-sync-db/verification.md`
- Modify: `docs/20-requirements/Requirements-Index.md`、`docs/20-requirements/functional/EPIC-04*.md`

- [ ] **Step 1: 全量测试**

Run: `cd services/api && uv run ruff check . && uv run ruff format --check . && uv run pytest -v`；`pnpm -r test && pnpm -r lint`；`for f in scripts/tests/*.test.sh; do bash "$f" || exit 1; done`
Expected: 全部通过；记录用例数与耗时。

- [ ] **Step 2: 本地 Compose 端到端**

按 spec 每条 AC 逐项执行（含 design 的 PO 两种配置、两个同步库、停止 / 恢复同步库、删除结果撤销、补数、删除记录及其失败重试、`db-roles.sh` 实际建库与 AC-FR-ENTRY-010-01、全库备份与恢复校验），每条在 `verification.md` 记录命令、结果与证据。环境缺失（如本机没有 Docker）时记录为阻塞，不得写成通过。

- [ ] **Step 3: 标注需求迁移**

把 `Requirements-Index.md` 与 EPIC-04 中 FR-ENTRY-010/011/012 标为“已迁移到 `openspec/specs/result-sync/spec.md`，当前版本（负责人 2026-12-02 确认）”，写版本历史。

- [ ] **Step 4: 校验 change**

Run: `openspec validate result-sync-db --strict`
Expected: `Change 'result-sync-db' is valid`。

- [ ] **Step 5: Commit**

```bash
git add openspec/changes/result-sync-db/verification.md docs/20-requirements
git commit -m "[docs] record result sync verification and mark FR-ENTRY-010/011/012 migrated"
```

---

## AC 覆盖索引

| AC | 任务 |
|---|---|
| AC-FR-ENTRY-010-01 | 1（集成）、27（Compose 实测） |
| -010-02 | 5、16、20 |
| -010-03 | 14 |
| -010-04 | 5、16、20 |
| -010-05 | 14 |
| -010-06 | 4、16、20 |
| -010-07 | 17 |
| -010-08 | 16（枚举全部路由） |
| -010-09 | 17 |
| -010-10 | 14、16、20 |
| AC-FR-ENTRY-011-01 | 14 |
| -011-02 / -04 | 12 |
| -011-03 | 12、15 |
| -011-05 / -06 | 14 |
| -011-07 / -08 | 15、19 |
| -011-09 | 19、25 |
| -011-10 / -11 | 19、25 |
| -011-12 | 15、19、25 |
| -011-13 / -14 | 13、18、25 |
| -011-15 / -16 / -17 | 19、21 |
| AC-FR-ENTRY-012-01 | 6 |
| -012-02 / -03 | 7、13 |
| -012-04 | 7 |
| -012-05 | 9、17 |
| -012-06 | 11、23 |
| -012-07 | 13 |
| -012-08 / -09 | 6、7 |
| -012-10 | 10、24 |
| -012-11 | 10、13 |
| -012-12 / -13 | 8、13 |
| -012-14 | 11、17、22 |
| -012-15 | 17、23 |
| -012-16 | 11、18、24 |
| -012-17 | 11、17、22 |
| -012-18 | 9、17、23 |
| AC-FR-PLAT-006-01 / -05 | 2 |
