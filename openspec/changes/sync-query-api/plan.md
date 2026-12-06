# 同步数据查询接口 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让平台管理员在同步规则上发布只读查询入口（`ruleCode`），下游应用以 Header 中的 `appid`/`appSecret` 直接 POST 查询同步库当前存量，按单据分页返回表头 + 明细的嵌套 JSON；配套接入应用、密钥常显、跨副本限流、双副本部署与查询监控。

**Architecture:** 同一镜像新增独立 FastAPI 应用 `app.query_main:app`（只含 `POST /api/integration/v1/query` 与 `GET /api/integration/healthz`），以 `saiflow-be-query-1/-2` 两个无状态副本运行，Caddy 按健康检查轮询转发。每个请求都从业务库实时读取应用、授权、发布状态与运行设置（不缓存，权限变更对两副本即时生效）；配额与并发占用用业务库中的计数表 / 租约表跨副本协调（不引入 Redis），协调失败即 503。目标数据默认经同步写入账号的只读会话（独立只读账号可选）、有界连接池、`REPEATABLE READ READ ONLY` 单事务读取，SQL 全部由已校验的 `query_config` 以 `psycopg.sql.Identifier` 生成。管理端接口仍在业务 API（`/api/v1/admin/...`），查询服务不承担任何同步写入。

**Tech Stack:** FastAPI、SQLAlchemy 2 async + asyncpg（业务库）、psycopg 3 async + `psycopg-pool`（同步库只读）、cryptography AESGCM、Alembic、pytest；React 18 + Ant Design 5 + TanStack Query + vitest（web-admin）；Caddy 2、Docker Compose、bash。

**Spec:** [specs/result-sync/spec.md](specs/result-sync/spec.md)（FR-ENTRY-016 ~ 027，AC 共 42 条）与 [proposal.md](proposal.md)。执行者必须同时读 spec；本计划只补充 spec 未定的实现决策。前置契约：[result-sync-db](../result-sync-db/specs/result-sync/spec.md)、[sync-rule-delete-tenant-select](../sync-rule-delete-tenant-select/specs/result-sync/spec.md)。工程规范：[Python-Backend-Structure.md](../../../docs/00-standards/Python-Backend-Structure.md)、[React-Frontend-Structure.md](../../../docs/00-standards/React-Frontend-Structure.md)、[UI-Design-System.md](../../../docs/00-standards/UI-Design-System.md)。

## 执行记录

- 2026-12-05：负责人选择 **Native**，由主会话逐项实现，最后执行一次独立全量审查；未授权提交、推送、部署或数据删除策略。
- 2026-12-05：负责人明确批准 C1/C2/C5/C6 推荐安全方案，[ADR-013](../../../docs/30-design/adr/ADR-013-integration-query-service.md) 状态 `accepted`；C9 改为查询调用记录默认 **30 天**后自动清理，可配置，不涉及业务数据、同步记录与操作审计。
- 2026-12-06：负责人要求同步库查询复用同步写入账号，无需另配独立只读账号；C5 与 Task 3/5/11/15 按此修订。新增回归覆盖无 reader 发布/查询、同账号免第二套口令、只读事务拒写、独立 reader 密文缺失拒绝及心跳探测；写入连接上限 17（原同步 5 + 两查询副本预算 12）。完整验证及 TEST 记录仍写 `verification.md`。
- 原生执行临时账本、测试日志和任务摘录统一置于 `temp/sync-query-api/`，不使用 skill 默认的 `.superpowers/sdd/`；完整结果写入本 change 的 `verification.md`。
- 依赖预检：Task 3 消费 Task 4 的 `IntegrationRuntime`，Task 5 消费 Task 6 的有效查询配置；实际顺序为 **1 → 2 → 4 → 3 → 6 → 5 → 7–19**，保留任务编号用于 AC 追溯。

## 负责人确认点（实施前逐项确认）

| # | 决策 | 本计划的选择 | 主要取舍 / 备选 |
|---|---|---|---|
| C1 | 安全边界 | 新增 **ADR-013**：应用密钥可由平台管理员持续查看（扩展 ADR-011，非替代）；同步修改 AGENTS.md 规则 7、Architecture、Data-Model、API-Spec。Task 1 完成并经确认后才写代码 | 不做 ADR 则违反规则 7 现有边界 |
| C2 | 加密主密钥 | 复用 `DATA_SOURCE_KEY`，附加数据 `integration:app:{appid}:secret:{version}` 做域隔离 | 备选：新增 `INTEGRATION_SECRET_KEY`，多一个需要轮换和备份的密钥 |
| C3 | 数据模型 | 迁移 `0029_sync_query_api`：`sync_rules` 加 3 列、`sync_targets` 加 2 列，新增 7 张表（见 Task 2） | 编号登记表单独存在，保证删除规则后编号不复用 |
| C4 | 跨副本限流 | PostgreSQL 计数表（自然分钟固定窗口）+ 并发租约表；协调失败返回 503 | 固定窗口在分钟边界最多允许 2 倍突发；Redis 需新增基础设施和运维 |
| C5 | 同步库查询账号 | 负责人 2026-12-06 修订：默认复用写入凭据，查询会话与事务只读；独立只读账号可选，与写入用户名相同时无需第二套口令，独立账号检查跳过；发布不要求 reader | 复用时失去账号权限级只读隔离；查询只生成 SELECT，连接与事务保持只读 |
| C6 | 业务库查询角色 | 新角色 `saiflow_v3_query`（可选 `QUERY_DB_PASSWORD`，未配置/留空自动使用 `SYNC_DB_PASSWORD`）：可读配置相关表，可写查询记录、配额和心跳表，不能写其他业务表 | 不复用 `saiflow_v3_app`，满足 FR-ENTRY-025 的最小权限 |
| C7 | 路由与副本 | Caddy 只在 `APP_HOST` 上加 `handle /api/integration/*`（放在 `/api/*` 之前）：`lb_policy round_robin`、`health_uri /api/integration/healthz`、`health_interval 5s`、`fail_duration 30s`、`lb_try_duration 3s`；访问日志删除 `Appid`/`Appsecret` 请求头 | 若也要开放给 ADMIN/LINE 域名，需另行确认 |
| C8 | 运行设置默认值 | 查询超时 10s（1–60）；默认页大小 100；最大页大小 500（≤500）；每单明细上限 1000 行（1–10000）；响应上限 5,000,000 字节（100,000–20,000,000）；每个同步库连接池每副本 5（1–20）；等待连接 2s（1–10） | spec 只固定了 100/500；其余为初值，未承诺吞吐量 |
| C9 | 查询记录保留 | 运行设置项 `log_retention_days`，默认 30 天（负责人 2026-12-05 确认）（1–3650），由查询副本心跳循环分批删除过期记录 | PDPA 保留策略（PRD OQ-4、NFR-DATA-003）尚未定；可改为"不自动删除"或其他天数 |
| C10 | 租户归属判定 | 本期只支持“主表租户列”判定，子表必须通过任务关联列关联到主表，或带租户列；“专属单租户表”的归属方式暂缓，无法判定时返回 403 | spec 允许三种方式；暂缓专属表可减少一种配置形态，又不放宽隔离 |
| C11 | 配置过期 | 已发布规则改映射，或同步库 DDL 改变导致配置引用的列/表不存在时：查询返回 503 `integration_config_stale`；接口详情显示校验问题，不自动取消发布 | 备选：编辑规则时自动取消发布，但这会让下游无预警中断 |
| C12 | 单对象子表多行 | 查询时返回 503 `integration_ambiguous_child`，不返回数据 | spec 只要求"拒绝"，未规定状态码 |
| C13 | 分支 | 直接在 `develop` 上开发，不建 feature 分支（负责人 2026-12-04 决定）；提交、TEST 发布须另行授权 | — |
| C14 | 新增依赖 | `psycopg-pool`（psycopg 官方连接池） | 备选：自写信号量 + 每请求建连；远程同步库延迟更高 |
| C15 | 任务拆分 | 19 个任务，顺序：文档 → 数据 → 管理端后端 → 查询服务 → 部署 → 前端 → 验证 | — |

## Global Constraints

- Python 命令只在 `services/api/` 内执行：`uv run pytest …`、`uv run ruff check .`、`uv run ruff format --check .`；集成测试需要 `TEST_DB_*`，缺失时会 skip，skip 不能算作通过。前端命令：`pnpm --filter @saiflow/web-admin test|lint|build`；`pnpm generate:api-client`。
- 临时文件只放 `./temp/sync-query-api/`；`legacy/` 只读；`.claude/commands/opsx/**`、`.claude/skills/openspec-*` 不手改。
- 接口原文（spec）：`POST /api/integration/v1/query`，`Content-Type: application/json`。请求体只允许 `ruleCode`、`tenantId`（必填字符串）、`from` / `timestemp`（互斥，可选）、`page`、`pageSize`（整数）。Header `appid`、`appSecret`，名称大小写不敏感。响应键依次为 `requestId`、`ruleCode`、`page`、`pageSize`、`hasMore`、`items`。
- `tenantId` 必须匹配 `^[1-9][0-9]{0,18}$`，否则返回 400。`from` 必须匹配 `^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$`，并能按 Asia/Bangkok 解析为合法日期时间。`timestemp` 为严格整数（拒绝字符串、小数、布尔），单位毫秒，范围 0–253402300799999。
- 处理顺序固定：Header 认证 → 请求体校验 → 频率 → 并发 → 入口（发布 / 删除中 / 授权 / 归属）→ 读取。任何一步失败都不读目标数据。
- 状态码与错误码（沿用 `ErrorResponse{code,message_key,request_id,fields}`）：
  - 400 `integration_bad_request`（带 `fields`）、`integration_time_not_configured`
  - 401 `integration_unauthorized`（所有认证失败同一条文案）
  - 403 `integration_forbidden`、`integration_tenant_unverifiable`
  - 404 `not_found`
  - 405（GET）
  - 413 `integration_too_large`
  - 429 `integration_rate_limited`、`integration_concurrency_limited`（带 `Retry-After` 秒数，≥1）
  - 503 `integration_unavailable`、`integration_quota_unavailable`、`integration_config_stale`、`integration_ambiguous_child`
  - 504 `integration_timeout`
  - 管理端：422 `integration_config_invalid`、`integration_app_invalid`、`integration_runtime_invalid`；409 `sync_revision_conflict`、`sync_rule_deleting`
- 编号与凭据：
  - `ruleCode` = `R_` + 8 位 Crockford base32（`0123456789ABCDEFGHJKMNPQRSTVWXYZ`，`secrets.choice`），与登记表主键冲突时重试，最多 5 次。
  - `appid` = `app_` + `secrets.token_hex(8)`。
  - `appSecret` = `secrets.token_urlsafe(32)`。
  - 比较用 `hmac.compare_digest`。
- 加密：`encrypt_secret/decrypt_secret`（`app/services/data_source_security.py`）。附加数据为：
  - 应用密钥：`integration:app:{appid}:secret:{version}`
  - 只读账号：`sync:target:{id}:reader`
- 时间：
  - 目标表中不带时区的时间戳，按同步库会话时区解释（查询会话不覆盖 `TimeZone`，与写入 worker 一致）。
  - 输出一律转为 Asia/Bangkok，ISO 8601 带偏移（如 `2026-12-04T10:15:26+07:00`）；`date` 输出 `YYYY-MM-DD`。
  - 排序：同步时间升序，再按稳定身份升序；没有时间列时只按稳定身份排序。
- JSON 类型：
  - `numeric` 输出为 `str(Decimal)`，保留数据库标度。
  - 整数超出 ±(2^53−1) 输出为十进制字符串。
  - `float4/float8` 输出为 JSON number。
  - `json/jsonb` 原样输出；`bool`/`null` 原样输出。
  - `uuid` 及其余文本类输出为字符串。
  - 配置中出现 `bytea` 列时返回 422。
- 日志与记录：
  - 任何日志、错误、操作日志、查询记录都不得含 `appSecret`、完整 Header、连接串或口令、业务 JSON。
  - 查询记录只存白名单字段（Task 2 的 `integration_query_logs`）。
  - 认证失败时 `app_id` 为 NULL。
- 密钥明文响应（应用列表、详情、新建、轮换）：
  - 带 `Cache-Control: no-store`。
  - 每返回一个应用的明文就写一条操作日志 `integration.app.secret_view`（记录查看者、应用、时间）。
  - 前端只放 React Query 内存缓存，不写 localStorage/sessionStorage。
- 操作日志统一用 `record(db, Actor("admin", admin_id).event(action, target_type, target_id))`，action 列表：
  - `sync.rule.publish`、`sync.rule.unpublish`、`sync.rule.query_config`
  - `integration.app.create|update|status|rotate|secret_view`
  - `integration.runtime.save`
- 管理端接口一律 `get_admin` + `require_csrf_header`；普通用户会话或未登录返回 401。
- 每个改动映射到 FR-ENTRY-016 ~ 027。不实现 spec 之外的能力（令牌交换、CDC、DDL 执行、外部报警等）。
- 提交只在负责人授权后执行，在 `develop` 上按需选择文件提交，不带入无关改动（如未跟踪的 `docs/10-product/Data-Sync-Guide.md`、`User-Manual.md`）。提交信息格式：`[api|web-admin|deploy|docs] <说明> (FR-ENTRY-0xx)`。

## Review Focus

1. **共表中混有其他租户的明细**：子表按业务单号（非全局唯一）关联主表，且子表没有租户列，可能把 T2 的明细挂到 T1 的单据上。配置校验必须拒绝（422），只允许"关联到主表任务列"或"子表带租户列"。测试：Task 6 `test_child_link_without_tenant_or_job_column_is_rejected`、Task 10 `test_shared_table_child_rows_stay_in_tenant`。
2. **`timestemp` 被传成秒或布尔**：`1733270400`（秒）按毫秒解析是 1970 年，查询照常执行并返回全部存量，这符合 spec "不自动按秒猜测"；`true` 必须返回 400。测试：Task 8 `test_timestemp_rejects_bool_string_float`。
3. **分页期间同步改写数据**：第一页取完主表后，同步事务原子替换了某单据的表头和明细，同一响应内不能混合新旧版本。测试：Task 10 `test_concurrent_sync_does_not_mix_versions_in_one_response`。
4. **单据明细超大**：一份单据有 5000 行明细，超过每单上限 1000。必须返回 413，不能截断后返回成功，也不能把全部明细读进内存。测试：Task 10 `test_child_rows_over_limit_returns_413`（同时断言子表 SQL 带 `LIMIT`）。
5. **轮换宽限期跨副本**：旧密钥在副本 1 已到期，副本 2 不能因时钟或缓存继续接受。到期判断统一用业务库 `now()`，不用进程时钟。测试：Task 11 `test_previous_secret_expiry_uses_database_clock`。

---

## 文件结构

后端新增（`services/api/`）：

| 文件 | 职责 |
|---|---|
| `alembic/versions/0029_sync_query_api.py` | 迁移与 `saiflow_v3_query` 条件授权 |
| `app/models/integration.py` | 7 个新 ORM 模型 |
| `app/integration/__init__.py` | 空 |
| `app/integration/codes.py` | `new_rule_code()`、`new_appid()`、`new_secret()` |
| `app/integration/runtime.py` | `IntegrationRuntime`（`system_settings` key `integration.runtime`） |
| `app/integration/query_config.py` | `QueryConfig` 结构、默认推导、校验、索引建议 |
| `app/integration/request.py` | 请求体解析与时间换算（纯函数） |
| `app/integration/encode.py` | 列值 → JSON 值（纯函数） |
| `app/integration/executor.py` | 按配置生成 SQL、分页、嵌套、规模限制 |
| `app/integration/pools.py` | 按同步库的只读连接池 |
| `app/integration/auth.py` | 应用认证、入口与授权检查 |
| `app/integration/quota.py` | 跨副本频率与并发 |
| `app/integration/logs.py` | 写查询记录、按保留天数清理 |
| `app/integration/heartbeat.py` | 副本心跳与同步库探测 |
| `app/query_main.py` | 查询服务 FastAPI 应用 |
| `app/services/integration_app_service.py` | 接入应用增改、授权、启停、轮换、密钥读取 |
| `app/services/integration_monitor_service.py` | 查询记录检索、统计、健康与积压 |
| `app/schemas/integration.py` | 管理端与查询 DTO |
| `app/routers/admin_integration.py` | `/api/v1/admin/integration/*` |
| `tests/unit/integration/` | 纯函数单元测试 |
| `tests/integration/integration_helpers.py` | 发布规则、建应用、两副本客户端的 helper |
| `tests/integration/test_integration_*.py` | 集成测试 |

后端修改：`app/models/sync.py`、`app/models/__init__.py`、`app/schemas/sync.py`、`app/routers/admin_sync.py`、`app/services/sync_rule_service.py`、`app/services/sync_target_service.py`、`app/sync/connection.py`、`app/main.py`、`app/config.py`、`app/export_openapi.py`、`pyproject.toml`、`tests/integration/db_fixtures.py`、`tests/integration/sync_fixtures.py`。

前端（`apps/web-admin/src/`）：新增 `services/integration.ts`、`pages/sync/PublishDialog.tsx`、`pages/sync/ApiDetailDrawer.tsx`、`pages/sync/QueryConfigEditor.tsx`、`pages/sync/IntegrationAppsPage.tsx`、`pages/sync/QueryMonitorPage.tsx`、`i18n/integration.zh.ts`、`i18n/integration.en.ts` 及对应 `*.test.tsx`；修改 `pages/sync/SyncRulesPage.tsx`、`pages/sync/SyncTargetsPage.tsx`、`services/sync.ts`、`layout/AdminLayout.tsx`、`App.tsx`、`i18n/index.ts`。

部署：`scripts/deploy/compose.yaml`、`Caddyfile`、`db-roles.sql`、`db-roles.sh`、`sync-db.sql`、`env.example`；测试 `scripts/tests/compose-config.test.sh`、`db-roles.test.sh`、`sync-db.test.sh`。

文档：`docs/30-design/adr/ADR-013-integration-query-service.md`（新）、`ADR-011`（加"被扩展"链接）、`Architecture.md`、`Data-Model.md`、`API-Spec.md`、`openapi.json`、`openapi-integration.json`（新）、`AGENTS.md`（规则 7）、`docs/deployment/README.md`。

---

### Task 1: ADR-013 与凭据边界文档（C1、C2，FR-ENTRY-023/025）

**Files:** 新建 `docs/30-design/adr/ADR-013-integration-query-service.md`；修改 `ADR-011`、`Architecture.md`、`Data-Model.md`、`API-Spec.md`、`AGENTS.md`

- [x] **Step 1:** 写 ADR-013（状态 `proposed`）。决策内容：
  - (a) 应用密钥常显例外：仅平台管理员可见，AES-GCM 密文存库，主密钥按 C2，no-store，查看留痕；明确不扩展到 OCR、大模型、数据库口令；记录共享屏幕和截图风险。
  - (b) 独立查询服务两副本及其不覆盖的单点（VPS、Caddy、PostgreSQL）。
  - (c) PostgreSQL 配额协调优于 Redis 的理由。
  - (d) 同步库查询默认复用写入账号的只读会话，独立只读账号可选（C5，2026-12-06 修订）。
  - (e) `saiflow_v3_query` 角色（C6）。
- [x] **Step 2:** 负责人 2026-12-05 批准推荐安全方案，ADR 已设为 `accepted`。
- [x] **Step 3:** AGENTS.md 规则 7、Architecture、Data-Model 与 ADR-011 已同步接受的 ADR-013。API-Spec 导航待 Task 13 实际导出 OpenAPI 后更新，不链接尚不存在的生成物。
- [x] **Step 4:** `openspec validate sync-query-api --strict` 通过；已用专用搜索确认生效文档 ADR 链接。

### Task 2: 迁移 0029、模型与查询角色（C3、C6，FR-ENTRY-016/022/024/025/026）

**Files:** 新建 `alembic/versions/0029_sync_query_api.py`、`app/models/integration.py`；修改 `app/models/sync.py`、`app/models/__init__.py`、`tests/integration/db_fixtures.py`；测试 `tests/integration/test_integration_schema.py`

**Interfaces — Produces（全部在 schema `saiflow_v3`，`revision="0029"`，`down_revision="0028"`）：**

- `sync_rules` 新增列：
  - `api_published bool NOT NULL DEFAULT false`
  - `rule_code varchar(16) NULL UNIQUE REFERENCES sync_rule_codes(code)`
  - `query_config jsonb NULL`
- `sync_targets` 新增列：`reader_username varchar(63) NULL`、`reader_password_cipher text NULL`
- `sync_rule_codes`：`code varchar(16) PK`、`rule_id bigint NULL REFERENCES sync_rules ON DELETE SET NULL`、`created_at`
  - 编号永不删除，因此不会复用。
- `integration_apps`：
  - 身份与说明：`id`、`appid varchar(40) UNIQUE`、`name varchar(100) UNIQUE`、`description varchar(1000)`
  - 状态与配额：`enabled bool`、`rate_per_minute int CHECK 1..100000`、`max_concurrency int CHECK 1..100`
  - 当前密钥：`secret_cipher text NOT NULL`、`secret_version int`
  - 旧密钥：`previous_secret_cipher text NULL`、`previous_secret_version int NULL`、`previous_secret_expires_at timestamptz NULL`
  - 通用列：`revision`、`created_by_admin_id`、`updated_by_admin_id`、`created_at`、`updated_at`
- `integration_app_grants`：
  - `id`
  - `app_id → integration_apps ON DELETE CASCADE`
  - `tenant_id → tenants`
  - `rule_id → sync_rules ON DELETE CASCADE`
  - `UNIQUE(app_id, tenant_id, rule_id)`
  - 索引 `(rule_id, tenant_id)`
- `integration_query_logs`：
  - 请求身份：`id bigint identity`、`request_id varchar(64)`、`created_at timestamptz`、`replica varchar(40)`
  - 调用方：`app_id bigint NULL ON DELETE SET NULL`
  - 白名单参数：`tenant_id bigint NULL`、`rule_code varchar(16) NULL`、`time_from timestamptz NULL`、`page int NULL`、`page_size int NULL`
  - 结果：`item_count int NULL`、`duration_ms int`、`status_code smallint`、`error_code varchar(40) NULL`
  - 索引 `(created_at)`、`(app_id, created_at)`、`(rule_code, created_at)`、`(request_id)`
- `integration_rate_windows`：`(app_id, window_start) PK`、`count int`
- `integration_leases`：`id uuid PK`、`app_id`、`replica`、`expires_at`；索引 `(app_id, expires_at)`
- `integration_nodes`：`replica varchar(40) PK`、`version`、`started_at`、`heartbeat_at`、`db_ok bool`、`targets jsonb`（`{"<target_id>": {"ok": bool, "checked_at": iso}}`）
- 条件授权：`IF EXISTS saiflow_v3_query`，授予：
  - `USAGE` on schema
  - `SELECT` on `sync_rules`、`sync_targets`、`sync_rule_codes`、`integration_apps`、`integration_app_grants`、`system_settings`、`tenants`
  - `SELECT, INSERT, DELETE` on `integration_query_logs`
  - `SELECT, INSERT, UPDATE, DELETE` on `integration_rate_windows`、`integration_leases`、`integration_nodes`
  - 对应序列的 `USAGE`
  - `saiflow_v3_app` 由已有的默认权限覆盖新表。
- 模型：`IntegrationApp`、`IntegrationAppGrant`、`IntegrationQueryLog`、`IntegrationRateWindow`、`IntegrationLease`、`IntegrationNode`、`SyncRuleCode`；`SyncRule.api_published/rule_code/query_config`；`SyncTarget.reader_username/reader_password_cipher`。

- [ ] **Step 1:** 写测试 `test_integration_schema.py`：
  - `test_upgrade_creates_integration_tables`：7 张表和新列存在。
  - `test_query_role_cannot_write_business_tables`：以 `saiflow_v3_query` 连接，`UPDATE sync_rules`、`INSERT integration_apps`、`DELETE jobs` 均抛 `InsufficientPrivilege`；`SELECT integration_apps` 和 `INSERT integration_query_logs` 成功。
  - `test_rule_code_survives_rule_delete`：删规则后 `sync_rule_codes` 行仍在，`rule_id IS NULL`。
  - `test_downgrade_roundtrip`：`0029 → 0028 → 0029`。
- [ ] **Step 2:** `db_fixtures._ensure_app_role` 增加 `saiflow_v3_query LOGIN PASSWORD 'local-query'`（`NOSUPERUSER NOCREATEDB NOCREATEROLE`），新增常量 `QUERY_ROLE`、`QUERY_ROLE_PASSWORD`。把新表加入 truncate 列表。
- [ ] **Step 3:** 运行 `uv run pytest tests/integration/test_integration_schema.py -v`，预期失败。
- [ ] **Step 4:** 实现迁移与模型。
- [ ] **Step 5:** 再次运行同一测试，并运行 `uv run pytest tests/integration/test_migrations.py -v`，预期通过。
- [ ] **Step 6:** 提交（需授权）`[api] add sync query API schema and query role (FR-ENTRY-016, FR-ENTRY-022)`。

### Task 3: 同步库只读账号（C5，FR-ENTRY-025）

**Files:** 修改 `app/schemas/sync.py`、`app/services/sync_target_service.py`、`app/sync/connection.py`、`app/services/data_source_security.py`、`tests/integration/sync_fixtures.py`；测试 `tests/integration/test_sync_targets.py`、`test_sync_db_roles.py`

**Interfaces — Produces：**

- `SyncTargetIn` 增加 `reader_username: str | None`（≤63）、`reader_password: str | None`。
  - 独立 reader 口令留空表示保留原口令；`reader_username` 为空或等于写入用户名时清除独立 reader 密文，不要求第二套口令。
- `SyncTargetOut` 增加 `reader_username: str | None`、`reader_configured: bool`。
- `sync_target_reader_context(target_id: int) -> bytes` 返回 `b"sync:target:{id}:reader"`。
- `check_target` 增加检查项 `reader_connect`、`reader_read_only`、`reader_no_business_access`，不填只读账号或与写入用户名相同时为 `skipped` 且不影响 `ok`。
  - `reader_read_only` 的通过条件（全部满足）：
    - 不是超级用户，也没有 `CREATEROLE`、`CREATEDB`；
    - schema 有 `USAGE`，没有 `CREATE`；
    - 数据库没有 `CREATE`；
    - schema 内所有表上 `has_table_privilege` 的 `INSERT/UPDATE/DELETE/TRUNCATE` 全为假；
    - 账号不是写入账号本身。
- `async def connect_reader(settings, target, rt: IntegrationRuntime) -> dict`：返回 psycopg 连接参数。无独立 reader 时解密写入口令并使用 writer；独立 reader 密文缺失或损坏时安全拒绝，不回退 writer。
  - 地址规则复用 `_target_address`。
  - 会话参数 `options` 为 `-c statement_timeout={query_timeout_ms} -c lock_timeout=1000 -c search_path={schema} -c default_transaction_read_only=on -c idle_in_transaction_session_timeout={(query_timeout+5)*1000}`。
  - `application_name = "saiflow-query"`。
- `sync_fixtures`：常量 `SYNC_READER = "saiflow_sync_test_reader"`。`ensure_sync_db` 同时创建只读账号：
  - `CONNECTION LIMIT 12`；
  - `GRANT CONNECT`（不含 `TEMPORARY`）、`USAGE`、`SELECT ON ALL TABLES`；
  - `ALTER DEFAULT PRIVILEGES FOR ROLE {owner} … GRANT SELECT ON TABLES`。

- [ ] **Step 1:** 写测试：
  - `test_reader_cannot_write_or_ddl`：只读账号 `INSERT/DELETE` 目标行与 `CREATE TABLE` 都抛 `InsufficientPrivilege`，`SELECT` 成功（AC-FR-ENTRY-025-01）。
  - `test_reader_cannot_connect_business_db`。
  - `test_check_accepts_writer_as_reader`：写入用户名填入 reader 时，独立 reader 检查 `ok=true, skipped=true`。
  - `test_same_reader_reuses_writer_password`：同账号无需第二套口令；`test_missing_separate_reader_cipher_does_not_use_writer`：独立 reader 密文缺失拒绝，不回退。
  - `test_reader_password_never_returned`：响应、`last_check`、日志中都不出现口令。
  - `test_blank_reader_password_keeps_cipher`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行 `uv run pytest tests/integration/test_sync_targets.py tests/integration/test_sync_db_roles.py -v`，预期通过。
- [ ] **Step 3:** 提交（需授权）。

### Task 4: 查询运行设置（C8、C9，FR-ENTRY-024）

**Files:** 新建 `app/integration/runtime.py`、`app/schemas/integration.py`（运行设置部分）、`app/routers/admin_integration.py`（运行设置部分）；修改 `app/main.py`；测试 `tests/unit/integration/test_runtime.py`、`tests/integration/test_integration_runtime.py`

**Interfaces — Produces：**

- `class IntegrationRuntime(BaseModel)`：`frozen`，`extra="forbid"`。字段：

  | 字段 | 默认值 | 范围 |
  |---|---|---|
  | `query_timeout_seconds` | 10 | 1–60 |
  | `default_page_size` | 100 | 1–500 |
  | `max_page_size` | 500 | 1–500 |
  | `max_child_rows_per_document` | 1000 | 1–10000 |
  | `max_response_bytes` | 5_000_000 | 100_000–20_000_000 |
  | `pool_max_per_target` | 5 | 1–20 |
  | `pool_wait_seconds` | 2 | 1–10 |
  | `log_retention_days` | 30 | 1–3650 |
  | `revision` | — | — |
  | `updated_by_admin_id` | — | — |

  - 校验器：`default_page_size <= max_page_size`。
- `load_integration_runtime(db) -> IntegrationRuntime`、`save_integration_runtime(db, body, admin_id) -> IntegrationRuntime`：结构照搬 `app/sync/runtime.py`。
  - 锁常量 `INTEGRATION_RUNTIME_LOCK = 4207101`。
  - 校验失败返回 422 `integration_runtime_invalid` 并带 `fields`；版本不符返回 409 `sync_revision_conflict`；保存时写操作日志 `integration.runtime.save`。
- 接口：`GET/PUT /api/v1/admin/integration/settings/runtime`（`adminIntegrationGetRuntime`/`adminIntegrationSaveRuntime`），响应体额外包含 `limits`：每个字段的 `{min, max, default}`，供页面显示允许范围。
- 在 `app/main.py` 注册 `admin_integration.router`。

- [ ] **Step 1:** 写测试：
  - `test_default_larger_than_max_rejected`、`test_max_page_over_500_rejected`：422，原值不变。
  - `test_save_bumps_revision_and_audits`。
  - `test_stale_revision_conflicts`。
  - `test_user_session_gets_401`（AC-FR-ENTRY-024-03、027-04）。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 5: 规则发布与 ruleCode（FR-ENTRY-016、027）

**Files:** 修改 `app/services/sync_rule_service.py`、`app/schemas/sync.py`、`app/routers/admin_sync.py`；新建 `app/integration/codes.py`；测试 `tests/integration/test_integration_publish.py`、`tests/unit/integration/test_codes.py`

**Interfaces — Consumes:** Task 2 的模型；Task 6 的 `effective_config()` 与 `validate_query_config()`。**执行顺序：先做 Task 6 再做 Task 5**（编号保留，便于与 AC 覆盖表对应）。

**Interfaces — Produces：**

- `async def set_publish(db, settings, rule_id: int, published: bool, revision: int, admin_id: int) -> SyncRule`：
  - 锁规则；状态为 `DELETING` 时返回 409 `sync_rule_deleting`；版本不符返回 409 `sync_revision_conflict`。
  - 发布只要求有效查询配置，不要求同步库另配 reader。
  - `query_config` 为空时按 Task 6 推导并保存；校验不过返回 422 `integration_config_invalid`。
  - 首次发布生成编号，插入 `sync_rule_codes` 并写入 `rule.rule_code`；之后的发布 / 取消发布不改编号。
  - `revision += 1`，写操作日志 `sync.rule.publish|unpublish`。
  - 同状态重复提交也照样成功并递增 revision（幂等语义由版本号保证）。
- 接口：`POST /api/v1/admin/sync/rules/{id}/publish`，请求体 `SyncRulePublishIn{published: bool, revision}`，操作 ID `adminSyncPublishRule`，响应 `SyncRuleOut`。
- `SyncRuleOut` 增加 `api_published: bool`、`rule_code: str | None`。
- `list_rules(..., api_status: Literal["PUBLISHED","UNPUBLISHED"] | None)` 及同名查询参数。
- `copy_rule`：新规则 `api_published=False`、`rule_code=None`、`query_config=None`，不复制授权。
- `codes.new_rule_code() -> str`、`new_appid() -> str`、`new_secret() -> str`。

- [ ] **Step 1:** 写测试：
  - `test_publish_unpublish_republish_keeps_code`：三次操作后编号相同，并有三条操作日志（AC-FR-ENTRY-016-01）。
  - `test_copy_gets_new_code_and_no_grants`。
  - `test_stale_revision_publish_returns_409_and_keeps_state`（AC-016-02）。
  - `test_deleting_rule_publish_returns_409`（AC-016-05）。
  - `test_pause_or_disable_keeps_published`（AC-016-04 的管理端部分）。
  - `test_filter_by_api_status`。
  - `test_publish_stores_derived_config`、`test_publish_without_reader_uses_write_account`。
  - 单元测试 `test_rule_code_format`：匹配 `^R_[0-9A-HJKMNP-TV-Z]{8}$`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行 `uv run pytest tests/integration/test_integration_publish.py tests/integration/test_sync_api_rules.py tests/integration/test_sync_api_rule_delete.py -v`，预期通过。提交（需授权）。

### Task 6: 查询配置——结构、默认推导与校验（FR-ENTRY-017）

**Files:** 新建 `app/integration/query_config.py`；修改 `app/services/sync_rule_service.py`、`app/schemas/sync.py`、`app/routers/admin_sync.py`；测试 `tests/unit/integration/test_query_config.py`、`tests/integration/test_integration_query_config.py`

**Interfaces — Produces：**

```python
class OutputColumn(_Strict):  column: str; name: str; hidden: bool = False
class MainSpec(_Strict):
    table: str
    mode: Literal["DOCUMENT", "LINE_GROUP"] = "DOCUMENT"
    identity_columns: list[str]          # LINE_GROUP: [group column]
    job_column: str | None = None         # column mapped from sys.job_id
    tenant_column: str | None = None      # None → 403 integration_tenant_unverifiable at query time
    synced_at_column: str | None = None
    columns: list[OutputColumn]
class ChildSpec(_Strict):
    table: str; name: str; shape: Literal["array", "object"]
    link_column: str; parent_column: str
    tenant_column: str | None = None
    order_columns: list[str] = []
    columns: list[OutputColumn]
class QueryConfig(_Strict):
    main: MainSpec; children: list[ChildSpec] = Field(default_factory=list, max_length=10)
```

- `derive_default(config: RuleConfig, tables: dict[str, TableInfo]) -> QueryConfig | None`：
  - 首个 `DOCUMENT` 步骤作为主表，`mode="DOCUMENT"`；`job_column`/`tenant_column`/`synced_at_column` 分别取来源为 `sys.job_id`/`sys.tenant_id`/`sys.synced_at` 的列；`identity_columns=[job_column]`。
  - `LINE` 步骤：`shape="array"`，`link_column=step.link_column`，`parent_column=main.job_column`，`order_columns=[row_no_column]`（有值时）。其他 `DOCUMENT` 步骤为 `shape="object"`。
  - 子表的 `name` = 步骤 `key`。`columns` = 该步骤已映射的列，`name` 等于列名。
  - 没有 `DOCUMENT` 步骤时：首个 `LINE` 步骤作为主表，`mode="LINE_GROUP"`，`identity_columns=[link_column]`，并有一个 `name=步骤 key` 的数组子表指向同一张表。
  - 含 `SQL` 步骤的规则返回 `None`，由管理员手工配置。
- `validate_query_config(cfg, tables) -> list[Issue]`（复用 `app/sync/issues.Issue`，错误码前缀 `integration_`）。各检查项及错误码：

  | 检查 | 错误码 |
  |---|---|
  | 表或列不存在 | `table_missing` / `column_missing` |
  | 输出名称重复（含子表名与主字段重名） | `name_conflict` |
  | DOCUMENT 主表身份列不是可验证的非空 PK/唯一约束（不能仅凭 `job_column` 声明放行） | `identity_not_unique` |
  | 子表无 `tenant_column`，且不是关联到主表全局唯一非空任务列或同表 LINE_GROUP 的安全自关联 | `child_tenant_unsafe` |
  | `shape="object"` 时 `link_column` 不在唯一约束中，且不是 `DOCUMENT` 步骤的任务列（只提示，查询时多行返回 503） | `object_not_unique`（warning） |
  | 使用 `bytea` 列 | `type_unsupported` |
  | 主表租户列缺失 | `tenant_unverifiable`（warning，不阻止保存或发布） |
  | 缺少租户/时间前导索引 | `index_missing`（warning，附 `CREATE INDEX` 建议文本，不执行） |

- `async def effective_config(db, settings, rule) -> tuple[QueryConfig | None, list[Issue], bool]`：返回 `(配置, 问题, 是否为推导值)`。
- 接口：
  - `GET /api/v1/admin/sync/rules/{id}/query-config`（`adminSyncGetQueryConfig`）→ `{config, derived, issues, tables: {name: TableInfoOut}}`。
  - `PUT /api/v1/admin/sync/rules/{id}/query-config`（`adminSyncSaveQueryConfig`），请求体 `{config, revision}`：有 error 级问题时返回 422 `integration_config_invalid`（`details.issues`），既有配置不变；成功时 `revision += 1`，写操作日志 `sync.rule.query_config`。

- [ ] **Step 1:** 写单元测试：
  - `test_header_lines_default`：PO 表头 + 明细映射推导出 `lines` 数组、行号排序、租户/时间/任务列（AC-FR-ENTRY-017-01）。
  - `test_lines_only_default_is_line_group`。
  - `test_sql_rule_has_no_default`。
  - `test_child_link_without_tenant_or_job_column_is_rejected`（Review Focus 1）。
  - `test_array_name_conflicts_with_main_column`。
  - `test_missing_link_column_rejected`（AC-017-02）。
  - `test_missing_synced_at_is_not_an_error`（AC-017-03）。
- [ ] **Step 2:** 写集成测试：
  - `test_put_invalid_config_returns_422_and_keeps_old`。
  - `test_get_returns_derived_then_saved`。
- [ ] **Step 3:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 7: 接入应用管理与密钥常显（FR-ENTRY-022、023）

**Files:** 新建 `app/services/integration_app_service.py`；修改 `app/schemas/integration.py`、`app/routers/admin_integration.py`；测试 `tests/integration/test_integration_apps.py`

**Interfaces — Produces（前缀 `/api/v1/admin/integration`）：**

| 方法 | 路径 | operation_id | 说明 |
|---|---|---|---|
| GET | `/apps` | `adminIntegrationListApps` | 每项含 `app_secret`、`grants`、`last_called_at`（取自查询记录最新的成功或失败记录） |
| POST | `/apps` | `adminIntegrationCreateApp` | 201 |
| GET | `/apps/{id}` | `adminIntegrationGetApp` | |
| PUT | `/apps/{id}` | `adminIntegrationUpdateApp` | `name, description, rate_per_minute, max_concurrency, grants[{tenant_id, rule_id}], revision` |
| POST | `/apps/{id}/status` | `adminIntegrationSetAppStatus` | `{enabled, revision}` |
| POST | `/apps/{id}/rotate` | `adminIntegrationRotateSecret` | `{previous_expires_at: AwareDatetime \| null, revision}`，null 表示旧密钥立即失效 |

- `IntegrationAppOut`：`id, appid, name, description, enabled, rate_per_minute, max_concurrency, app_secret, previous_secret_expires_at, grants[{tenant_id, tenant: OwnerItem, rule_id, rule_name, rule_code}], last_called_at, revision, created_at, updated_at`。
- 授权校验（不合法返回 422 `integration_app_invalid` 并带 `fields`）：
  - 租户必须存在；
  - 规则必须存在、已有 `rule_code` 且状态不是 `DELETING`；
  - 授权对不重复；
  - 上限值超出 Task 2 的 CHECK 范围。
- 轮换规则：
  - `previous_expires_at` 必须晚于数据库 `now()`，且不超过 `now() + 30 天`（上限用于防止误填，未预设默认宽限期）。
  - 轮换后 `secret_version += 1`，当前密钥移到 previous。
- 所有返回明文的接口都设 `Cache-Control: no-store`，并按 Global Constraints 写查看日志。

- [ ] **Step 1:** 写测试：
  - `test_create_generates_unique_random_credentials`：两个应用的 appid 和密钥都不同，密钥不等于 `demo_not_valid_example`，长度 ≥ 43（AC-FR-ENTRY-022-01）。
  - `test_invalid_grant_or_limit_returns_422_and_saves_nothing`。
  - `test_list_and_detail_show_full_secret_no_store_and_audit_view`：完整明文、`Cache-Control: no-store`，每个应用一条 `integration.app.secret_view`，操作日志 JSON 中不含密钥（AC-023-01）。
  - `test_user_session_or_owner_gets_401`（AC-023-01、027-04）。
  - `test_db_stores_only_ciphertext`：数据库所有文本列都不含明文。
  - `test_swapped_cipher_does_not_decrypt`：把 A 的密文写到 B 后读取 B，返回 503（AC-023-02）。
  - `test_rotate_keeps_appid_and_sets_previous`。
  - `test_rotate_expiry_over_30_days_rejected`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 8: 请求解析与时间换算（FR-ENTRY-018）

**Files:** 新建 `app/integration/request.py`；测试 `tests/unit/integration/test_request.py`

**Interfaces — Produces：**

- `@dataclass(frozen=True) class ParsedQuery: rule_code: str; tenant_id: int; since: datetime | None; page: int; page_size: int`
- `parse_query(raw: bytes, content_type: str | None, rt: IntegrationRuntime) -> ParsedQuery`：
  - `content_type` 不是 `application/json`（允许 `; charset=utf-8`）、JSON 无法解析、顶层不是对象 → 400 `integration_bad_request`。
  - pydantic 严格模型 `extra="forbid"`（`appid`、`appSecret`、`stepKey`、`sql`、`table`、`columns` 等多余字段 → 400，`fields` 为该字段名）。
  - `from` 与 `timestemp` 同时出现 → 400，`fields=["from","timestemp"]`。
  - `page` 范围 1..2^31−1，缺省 1。`pageSize` 范围 1..`rt.max_page_size`，缺省 `rt.default_page_size`；越界返回 400，不截断。
  - 返回的 `since` 为 UTC 带时区时间。

- [ ] **Step 1:** 写测试：
  - `test_from_and_ms_are_equivalent`：`"2026-12-01 00:00:00"` 与 `1796058000000` 得到同一个 `since`，即 `2026-11-30T17:00:00Z`（AC-FR-ENTRY-018-03）。
  - `test_both_time_fields_rejected`。
  - `test_invalid_date_rejected`：`"2026-02-30 00:00:00"`、`"2026-12-01T00:00:00"`。
  - `test_timestemp_rejects_bool_string_float`：`true`、`"1796058000000"`、`1.5`（Review Focus 2，AC-018-04）。
  - `test_missing_required_and_extra_fields`：缺 `ruleCode`、出现 `stepKey`、出现 `appSecret`（AC-018-02）。
  - `test_page_bounds`：`page=0`、`pageSize=0`、`pageSize=501` 均为 400（AC-020-02）。
  - `test_tenant_id_must_be_digits`：`"01"`、`"abc"`、`1024`（数字类型）均为 400。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行 `uv run pytest tests/unit/integration/test_request.py -v`，预期通过。提交（需授权）。

### Task 9: JSON 值编码（FR-ENTRY-019）

**Files:** 新建 `app/integration/encode.py`；测试 `tests/unit/integration/test_encode.py`

**Interfaces — Produces：**

- `encode_value(value: Any, session_tz: ZoneInfo) -> Any`：规则见 Global Constraints 的"JSON 类型"。
  - 不带时区的 `datetime` 先附上 `session_tz`，再转换到 Asia/Bangkok。
  - `time` 类型输出为 `HH:MM:SS[.ffffff]`。
- `dumps(payload) -> bytes`：`json.dumps(..., ensure_ascii=False, separators=(",", ":")).encode()`。

- [ ] **Step 1:** 写测试 `test_amount_bigint_bool_null_json_and_timestamp`（AC-FR-ENTRY-019-03）：
  - `Decimal("1234.50")` 编码为 `"1234.50"`。
  - `2**53` 编码为 `"9007199254740992"`；`2**53-1` 保持 int。
  - `True`、`None`、`{"a":[1]}` 原样输出。
  - UTC 带时区时间 `2026-12-04T03:15:26Z` 编码为 `"2026-12-04T10:15:26+07:00"`。
  - 不带时区的时间配合 `session_tz=UTC` 得到同样结果。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 10: 查询执行器（FR-ENTRY-016、017、019、020、021、024）

**Files:** 新建 `app/integration/executor.py`、`app/integration/pools.py`；修改 `pyproject.toml`（`psycopg-pool`）；测试 `tests/integration/test_integration_executor.py`

**Interfaces — Consumes:** Task 6 的 `QueryConfig`、Task 8 的 `ParsedQuery`、Task 9 的 `encode_value/dumps`、Task 3 的 `connect_reader`。

**Interfaces — Produces：**

- `class ReaderPools`：
  - `async def connection(self, settings, target: SyncTarget, rt) -> AsyncContextManager[AsyncConnection]`。
  - 按 `(target.id, target.revision)` 缓存 `AsyncConnectionPool(min_size=0, max_size=rt.pool_max_per_target, timeout=rt.pool_wait_seconds)`；revision 变化时关闭旧池。
  - 取不到连接或连不上 → 503 `integration_unavailable`。
  - `close_all()`。
- `@dataclass class QueryPage: items: list[dict]; has_more: bool`
- `async def run_query(conn, schema: str, cfg: QueryConfig, q: ParsedQuery, rt) -> QueryPage`，按以下顺序执行：
  1. 主表没有 `tenant_column` → 403 `integration_tenant_unverifiable`。`q.since` 不为空但没有 `synced_at_column` → 400 `integration_time_not_configured`。这两项都在开事务之前判断。
  2. `BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY`。读取 `current_setting('TimeZone')`，作为 `session_tz`。
  3. 主表：
     - `DOCUMENT` 模式：`SELECT {输出列 ∪ 身份列 ∪ job/parent 列} FROM {schema}.{table} WHERE {tenant} = %(t)s [AND {synced} >= %(since)s] ORDER BY {synced}, {identity…} LIMIT %(n)s OFFSET %(o)s`，其中 `n = page_size + 1`。
     - `LINE_GROUP` 模式：`SELECT {group} FROM … WHERE tenant … GROUP BY {group} [HAVING max({synced}) >= %(since)s] ORDER BY max({synced}), {group}`。
     - `tenant_id` 作为 `str` 绑定（psycopg 以 unknown 类型发送，整数列和文本列都适用）。
  4. 每个子表：`SELECT … WHERE {link} = ANY(%(ids)s) [AND {child_tenant} = %(t)s] ORDER BY {link}, {order_columns…}, {ctid 以外的全部输出列} LIMIT %(cap)s`，其中 `cap = len(ids) * max_child_rows_per_document + 1`。
     - 任意一份单据超过每单上限，或总数达到 `cap` → 413 `integration_too_large`。
     - `object` 形态下同一份单据出现多行 → 503 `integration_ambiguous_child`。
     - 没有子记录时，数组为 `[]`、对象为 `null`。
  5. 组装 `items`：主表输出列按 `name` 展开（隐藏列不输出），子表挂在 `name` 下。`LINE_GROUP` 模式下每项为 `{group 列名: 值, 子表 name: [...]}`。
  6. 序列化后超过 `max_response_bytes` → 413（在 Task 13 统一检查整体响应）。
  7. 遇到 `UndefinedTable/UndefinedColumn` → 503 `integration_config_stale`；遇到 `QueryCanceled` → 504 `integration_timeout`。
- 整体超时由调用方 `asyncio.timeout(rt.query_timeout_seconds + 1)` 控制；超时后调用 `conn.cancel_safe()` 并丢弃这条连接。

- [ ] **Step 1:** 写测试。所有测试在 `sync_conn` 中建表并插入数据，用 `SYNC_READER` 连接执行：
  - `test_header_and_two_lines_nested_once`：PO-1024 两行，`lines` 按 row_no 排序，没有重复表头，没有 `stepKey`（AC-FR-ENTRY-019-01、019-04，示例 JSON 的键和值逐项断言）。
  - `test_empty_children_and_single_step_shapes`（AC-019-02）。
  - `test_shared_table_returns_both_rules_rows_for_tenant`：没有来源规则列，返回同租户两条规则写入的行（AC-016-03）。
  - `test_shared_table_child_rows_stay_in_tenant`：T1 查询不出现 T2 的主表和子表数据（AC-021-04）。
  - `test_missing_tenant_column_returns_403_without_query`。
  - `test_sql_step_only_configured_tables_returned`（AC-017-02）。
  - `test_no_synced_at_column`：不带时间返回存量；带 `since` 返回 400（AC-017-03）。
  - `test_since_threshold_inclusive`：早于、等于、晚于阈值的三行分别得到 0、1、1 次返回（AC-018-03）。
  - `test_101_documents_two_pages`：每页 100 份 + `hasMore=true`，第二页 1 份 + `hasMore=false`，两页不重复，明细完整（AC-020-01）。
  - `test_page_past_end_is_empty`（AC-020-02）。
  - `test_concurrent_sync_does_not_mix_versions_in_one_response`：用包装后的连接，在主表查询之后、子表查询之前，由另一连接提交一次表头 + 明细的原子替换；本次返回仍是旧版本（AC-020-03，Review Focus 3）。
  - `test_child_rows_over_limit_returns_413`（Review Focus 4，AC-024-02）。
  - `test_statement_timeout_returns_504_and_releases_connection`：配置中加入 `pg_sleep` 视图列，超时设为 1s。
  - `test_dropped_column_returns_config_stale`。
  - `test_object_child_with_two_rows_is_ambiguous`。
  - `test_pool_exhausted_returns_503`：`pool_max_per_target=1`，第一个连接被占用。
- [ ] **Step 2:** 运行 `uv run pytest tests/integration/test_integration_executor.py -v`，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 11: 认证与入口检查（FR-ENTRY-016、021、022）

**Files:** 新建 `app/integration/auth.py`；测试 `tests/integration/test_integration_auth.py`

**Interfaces — Produces：**

- `async def authenticate(db, settings, appid: str | None, secret: str | None) -> IntegrationApp`：
  - Header 缺失或为空、appid 未知、应用停用、密钥不符 → 401 `integration_unauthorized`，所有情况同一条文案。
  - 旧密钥只在 `previous_secret_expires_at > now()`（数据库时钟）时比较。
  - 解密失败 → 503 `integration_unavailable`。
  - 每次请求都查库，不缓存。
- `async def resolve_entry(db, app, q: ParsedQuery) -> tuple[SyncRule, SyncTarget, QueryConfig]`：
  - `rule_code` 不存在、未发布、规则状态 `DELETING`、规则已删除 → 404。
  - `(app, tenant_id, rule_id)` 授权对不存在 → 403 `integration_forbidden`。
  - 同步库已停用 → 503 `integration_unavailable`；未配 reader 时解析正常，查询复用 writer。
  - 规则 `PAUSED`/`DISABLED` 照常返回。

- [ ] **Step 1:** 写测试：
  - `test_missing_wrong_body_only_or_disabled_returns_401`：错误体中没有 `appSecret` 字样，也没有匹配提示（AC-FR-ENTRY-021-01）。
  - `test_grants_are_pairs_not_cartesian`：只授权 `(T1,R1)`、`(T2,R2)` 时，`(T1,R2)` 和 `(T2,R1)` 均为 403（AC-021-03）。
  - `test_unpublished_and_deleting_return_404`（AC-016-04、016-05）。
  - `test_paused_rule_still_resolves`。
  - `test_previous_secret_valid_until_expiry`（AC-022-03）。
  - `test_previous_secret_expiry_uses_database_clock`：把 `expires_at` 设为数据库 `now() - 1s`，进程时钟用 freezegun/monkeypatch 回拨，仍返回 401（Review Focus 5）。
  - `test_immediate_rotation_rejects_old`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 12: 跨副本频率与并发（C4，FR-ENTRY-024）

**Files:** 新建 `app/integration/quota.py`；测试 `tests/integration/test_integration_quota.py`

**Interfaces — Produces：**

- `async def check_rate(db, app) -> None`：
  - 执行 `INSERT … (app_id, date_trunc('minute', now()), 1) ON CONFLICT DO UPDATE SET count = count + 1 WHERE count < :limit RETURNING count`。
  - 没有返回行 → 429 `integration_rate_limited`，`Retry-After = ceil(下一分钟开始 − now())`，最少 1。
  - 每次顺带删除该应用 1 小时前的窗口。
- `@asynccontextmanager async def lease(session_factory, app, rt, replica: str)`：
  - 在独立短事务中执行 `pg_advisory_xact_lock(4207102, app.id)`，删除该应用的过期租约，统计有效租约数。
  - 有效租约数 ≥ `max_concurrency` → 429 `integration_concurrency_limited`，`Retry-After: 1`。
  - 否则插入租约，`expires_at = now() + query_timeout + 5s`。
  - `finally` 中在新事务里删除租约；删除失败只记录一条不含业务数据的警告，租约到期后自然失效。
- 协调过程中出现任何数据库异常或超时（2s）→ 503 `integration_quota_unavailable`，不放行。

- [ ] **Step 1:** 写测试：
  - `test_rate_is_shared_across_two_replicas`：用两个独立的会话工厂（模拟两个副本）交替调用 `check_rate`，`limit=10` 时前 10 次成功，第 11 次抛 429 并带 Retry-After（AC-FR-ENTRY-024-01；Task 13 再用两个应用实例做端到端复验）。
  - `test_concurrency_limit_and_release`：两个占用中的请求阻塞在测试钩子上，第 3 个返回 429，释放一个后再请求成功。
  - `test_other_app_unaffected`。
  - `test_expired_lease_is_reclaimed`。
  - `test_coordinator_failure_returns_503`：在另一连接上 `LOCK TABLE integration_leases IN ACCESS EXCLUSIVE MODE`，超时后返回 503（AC-024-03）。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 13: 查询服务应用、查询记录与心跳（FR-ENTRY-018、021、023、025、026）

**Files:** 新建 `app/query_main.py`、`app/integration/logs.py`、`app/integration/heartbeat.py`；修改 `app/config.py`、`app/export_openapi.py`；测试 `tests/integration/test_integration_query_api.py`、`tests/integration/test_secrets_not_logged.py`

**Interfaces — Produces：**

- `Settings.query_replica: str = "query"`（环境变量 `QUERY_REPLICA`）。
- `create_query_app(settings) -> FastAPI`：
  - 包含 `RequestIdMiddleware` 与 `register_error_handlers`；`RequestValidationError` 改为 400。
  - `openapi_url="/api/integration/v1/openapi.json"`，`docs_url=None`。
  - lifespan 负责：创建业务库引擎、`ReaderPools`，启动心跳任务（每 15s：upsert `integration_nodes`；用 3s 超时对已发布规则涉及的同步库执行 `SELECT 1`，结果写入 `targets`；按 `log_retention_days` 每批删除 1000 行过期记录）。
  - 模块级 `app = create_query_app(Settings())`。
- `POST /api/integration/v1/query`（`integrationQuery`）：
  - 按 Global Constraints 的顺序处理；整体包在 `asyncio.timeout` 中。
  - 成功响应依次为 `{requestId, ruleCode, page, pageSize, hasMore, items}`，带 `Cache-Control: no-store`。
  - 响应字节超过上限 → 413。
- `GET /api/integration/healthz`：2s 内业务库 `SELECT 1` 成功返回 200 `{"status":"ok","replica":…}`，否则 503。
- `async def write_log(session_factory, entry: QueryLogEntry) -> None`：在 `finally` 中写入，失败时吞掉异常。
  - `item_count` 只在 200 时写入。
  - `app_id` 只在认证成功后写入。
  - `tenant_id`、`rule_code`、`time_from`、`page`、`page_size` 只在请求体解析通过后写入。
- `export_openapi` 增加参数 `--integration`，把查询应用导出为 `docs/30-design/openapi-integration.json`；同时更新 `packages/api-client/scripts/generate.sh`，生成时一并导出。

- [ ] **Step 1:** 写测试：
  - `test_header_post_returns_nested_json_case_insensitive_headers`：用 `APPID`/`appsecret` 大小写的 Header 和 spec 示例请求体（凭据为真实值）调用，不需要令牌（AC-FR-ENTRY-018-01）。
  - `test_get_does_not_query`：返回 405。
  - `test_auth_checked_before_body`：缺少 Header 且请求体非法时返回 401。
  - `test_revoke_then_disable_on_two_instances`：两个应用实例上，收权后的新请求均为 403，停用后均为 401（AC-021-02）。
  - `test_disable_app_does_not_touch_sync`：A 停用后返回 401，B 正常返回，目标行数不变（AC-022-02）。
  - `test_unpublish_blocks_both_instances_and_keeps_rows`（AC-016-04）。
  - `test_every_outcome_logged_safely`：触发 200/400/401/403/404/413/429/503/504，每种都有对应记录；记录行和 caplog 中都找不到密钥、Header 原文、请求体、业务值；401 记录的 `app_id IS NULL`（AC-023-03、026-01）。
  - `test_confirm_unaffected_when_query_tables_locked`：锁住配额表时，复核确认照常完成并登记 `sync_events`（AC-025-02）。
  - `test_healthz_reports_db_down`。
  - `test_heartbeat_upserts_node_and_purges_old_logs`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行 `uv run pytest tests/integration/test_integration_query_api.py tests/integration/test_secrets_not_logged.py -v`，预期通过。提交（需授权）。

### Task 14: 查询记录检索、统计与健康（FR-ENTRY-026）

**Files:** 新建 `app/services/integration_monitor_service.py`；修改 `app/routers/admin_integration.py`、`app/schemas/integration.py`；测试 `tests/integration/test_integration_monitor.py`

**Interfaces — Produces：**

- `GET /api/v1/admin/integration/logs`（`adminIntegrationListLogs`）：
  - 筛选参数：`created_from`、`created_to`、`app_id`、`tenant_id`、`rule_code`、`outcome: Literal["success","client_error","auth","rate_limited","server_error"] | None`、`status_code`、`request_id`、`page`、`page_size ≤ 100`。
  - 返回 `{items, total}`，项中包含 `app_name`（`app_id` 为空时为 null）。
- `GET /api/v1/admin/integration/monitor`（`adminIntegrationMonitor`），参数 `from`、`to`（默认最近 24 小时，最长 31 天，越界返回 422）。返回内容：
  - 概览：`total`、`success`、`success_rate`、`p95_ms`（`percentile_cont(0.95)`）、`rate_limited`、`non_success_by_code`。
  - `trend`：用 `date_bin` 分桶，范围 ≤ 48 小时按 1 小时，否则按 1 天。
  - `by_app`、`by_rule`：各取前 20。
  - `health`：
    - `nodes`：`[{replica, alive: heartbeat_at > now()-45s, heartbeat_at, version, db_ok}]`。
    - `targets`：`[{id, name, status, reachable, checked_at}]`，按各节点最近结果合并。
    - `backlog`：`{count, oldest_at, oldest_age_seconds}`，来自 `sync_events` 中 `PENDING`/`RETRYING` 的记录。
- 统计只基于记录表一次计数，因此两个副本不会重复计算。

- [ ] **Step 1:** 写测试：
  - `test_merged_stats_100_requests`：两个副本各写一部分记录，合计 95 次成功、3 次 429、2 次 503；结果为 `total=100`、`success_rate=0.95`、`rate_limited=3`、非成功合计 5（AC-FR-ENTRY-026-02）。
  - `test_find_by_request_id_and_outcome`（AC-026-01）。
  - `test_health_shows_backlog_and_unreachable_target_while_queries_succeed`（AC-026-03、025-03 健康部分）。
  - `test_stale_node_marked_not_alive`。
  - `test_user_session_401`。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 15: 部署——两副本、Caddy、角色（C6、C7，FR-ENTRY-025）

**Files:** 修改 `scripts/deploy/compose.yaml`、`Caddyfile`、`db-roles.sql`、`db-roles.sh`、`sync-db.sql`、`env.example`、`docs/deployment/README.md`；测试 `scripts/tests/compose-config.test.sh`、`db-roles.test.sh`、`sync-db.test.sh`

- [ ] **Step 1:** 先写测试：
  - compose：存在 `saiflow-be-query-1/-2` 两个服务，镜像与 api 相同；命令为 `uvicorn app.query_main:app --host 0.0.0.0 --port 8000`；`DB_USER=saiflow_v3_query`；`DB_PASSWORD=${QUERY_DB_PASSWORD:-${SYNC_DB_PASSWORD:-}}`，不另注入 `SYNC_DB_PASSWORD` 变量；`QUERY_REPLICA` 分别为 `query-1`/`query-2`；带 `healthcheck`。
  - Caddyfile：`APP_HOST` 块中 `handle /api/integration/*` 出现在 `handle /api/*` 之前，并含 `lb_policy round_robin`、`health_uri /api/integration/healthz`、`fail_duration`；日志过滤删除 `request>headers>Appsecret` 与 `Appid`。
  - db-roles：创建 `saiflow_v3_query`（`QUERY_DB_PASSWORD` 缺失/为空时使用 `SYNC_DB_PASSWORD`，两者均为空才设为 NOLOGIN），带 `CONNECTION LIMIT 20`、`statement_timeout '15s'`，`GRANT CONNECT`。`db-roles.sh` 通过环境变量名传递两套口令，不写命令行。实际 psql 测试覆盖未设置、空值、独立口令优先、两者均空禁用，以及 writer 仍无业务库 CONNECT、query 仍无业务表写权限（AC-FR-ENTRY-025-04）。
  - sync-db：创建只读角色 `${sync_db}_reader`（`SYNC_READER_PASSWORD`），带 `CONNECTION LIMIT 12`、仅 SELECT 和默认权限，且 `sync_fixtures` 中的语句与之一致。
- [ ] **Step 2:** 运行 `bash scripts/tests/compose-config.test.sh && bash scripts/tests/db-roles.test.sh && bash scripts/tests/sync-db.test.sh`，预期失败。实现。再运行，预期通过。
- [ ] **Step 3:** 部署 README 补充：`QUERY_DB_PASSWORD` 可省略并复用同步库口令、可选独立 reader 的配置步骤、副本故障时的表现（单副本失效时由另一副本承接；不是主机级高可用）。提交（需授权）。

### Task 16: 前端——服务层、同步规则页发布与接口详情（FR-ENTRY-016、017、027）

**Files:** 运行 `pnpm generate:api-client`；新建 `services/integration.ts`、`pages/sync/PublishDialog.tsx`、`pages/sync/ApiDetailDrawer.tsx`、`pages/sync/QueryConfigEditor.tsx`、`i18n/integration.zh.ts`、`i18n/integration.en.ts`；修改 `services/sync.ts`、`pages/sync/SyncRulesPage.tsx`、`pages/sync/SyncTargetsPage.tsx`、`i18n/index.ts`；测试 `pages/sync/rules.test.tsx`、`pages/sync/api-detail.test.tsx`、`pages/sync/targets.test.tsx`

**Interfaces — Produces：**

- `integrationApi`：`publish`、`getQueryConfig`、`saveQueryConfig`、`listApps`、`createApp`、`getApp`、`updateApp`、`setAppStatus`、`rotateSecret`、`listLogs`、`monitor`、`getRuntime`、`saveRuntime`。
- `integrationKeys`：`apps`、`logs`、`monitor`、`runtime`。

- [ ] **Step 1:** 写 vitest 测试：
  - `rules.test.tsx`：
    - API 状态列与同步状态列分开显示，ruleCode 可复制，API 状态可筛选。
    - 发布对话框文案包含"读取当前存量 / 不重新同步 / 共享表可能包含其他规则的同租户记录"。
    - 编辑、暂停、停用、复制、补数、版本、删除都在"更多"菜单中可用，并带 revision 调用。
    - 409 时显示冲突提示并刷新（AC-FR-ENTRY-027-01）。
  - `api-detail.test.tsx`：
    - 三个页签：查询配置、调用文档、授权应用。
    - 隐藏列后 JSON 预览同步更新。
    - 调用示例使用 POST，Header 为 `appid`/`appSecret`，`from` 格式为 `yyyy-MM-dd HH:mm:ss`，示例中有 `timestemp`；不出现 `token`、`stepKey`；示例密钥为 `<appSecret>` 占位（AC-027-02、017-01）。
    - 422 问题逐条显示。
  - `targets.test.tsx`：只读账号字段可填写，口令留空表示保留，检查项中显示只读账号的检查结果。
- [ ] **Step 2:** 运行 `pnpm --filter @saiflow/web-admin test`，预期失败。实现。JSON 预览由前端根据 `query-config` 返回的列类型生成示例值。再运行 `pnpm --filter @saiflow/web-admin test` 与 `lint`，预期通过。提交（需授权）。

### Task 17: 前端——接入应用页（FR-ENTRY-022、023、027）

**Files:** 新建 `pages/sync/IntegrationAppsPage.tsx`；修改 `App.tsx`（`/sync/apps`）、`layout/AdminLayout.tsx`（MENU 中 `nav.integrationApps`，放在 sync 分组）；测试 `pages/sync/integration-apps.test.tsx`、`layout/AdminLayout.test.tsx`

- [ ] **Step 1:** 写测试：
  - 列表直接显示完整 appid 和 appSecret，各有复制按钮，没有眼睛或遮罩控件；显示状态、授权摘要、最近调用。
  - 编辑页中授权按"租户 + 规则"成对添加和删除，并可填写频率和并发上限。
  - 轮换时可选择"立即失效"或填写失效时间。
  - 启停需要确认。
  - 测试断言：执行这些操作后 `localStorage`、`sessionStorage` 中都找不到密钥。
  - 有加载、空状态、失败、409 冲突四种状态（AC-FR-ENTRY-027-03、027-04、023-01）。
  - AdminLayout 菜单顺序测试同步更新。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行，预期通过。提交（需授权）。

### Task 18: 前端——查询监控页与运行设置（FR-ENTRY-024、026、027）

**Files:** 新建 `pages/sync/QueryMonitorPage.tsx`；修改 `App.tsx`（`/sync/monitor`）、`layout/AdminLayout.tsx`、`pages/sync/SyncSettingsPage.tsx`（查询上限分区）；测试 `pages/sync/query-monitor.test.tsx`、`pages/sync/settings.test.tsx`

- [ ] **Step 1:** 写测试：
  - 时间范围选择器、概览卡片（调用量、成功率、P95、429）、趋势、非成功分布、按应用/规则统计都使用接口数据。
  - 健康区：每个副本单独显示状态，同步库可达性、积压数量和最老时长单独显示，文案不出现"已追平"。
  - 调用记录可按结果和 requestId 筛选；可从记录跳转到应用和规则。
  - 无数据时显示空状态。
  - 中英文文案都存在（AC-FR-ENTRY-027-03、027-04、026-03）。
  - 运行设置分区显示当前值、允许范围和说明；422 时定位到具体字段（AC-024-03）。
- [ ] **Step 2:** 运行测试，预期失败。实现。再运行 `pnpm --filter @saiflow/web-admin test && pnpm --filter @saiflow/web-admin lint && pnpm --filter @saiflow/web-admin build`，预期通过。提交（需授权）。

### Task 19: 全量验证、浏览器验收与 verification.md

**Files:** 新建 `openspec/changes/sync-query-api/verification.md`

- [ ] **Step 1:** 在 `services/api` 中运行 `uv run ruff check . && uv run ruff format --check . && uv run pytest -v`。集成测试必须实际执行，不能被 skip；结果为 0 失败。
- [ ] **Step 2:** 运行 `pnpm generate:api-client` 后 `git status` 无差异（生成物已提交）；`pnpm -r lint && pnpm -r test && pnpm -r build` 通过；`openspec validate sync-query-api --strict` 通过。
- [ ] **Step 3:** 本地启动业务 API、两个查询服务实例（`QUERY_REPLICA=query-1/2`，不同端口）和 web-admin dev，用 browser-use 走查以下内容，截图放 `temp/sync-query-api/`：
  - 同步规则页的发布流程与接口详情；
  - 应用页的新建、轮换、启停；
  - 监控页（中英文）。

  用 curl 按 spec 示例调用两个实例，并停掉一个实例确认另一个继续响应。
- [ ] **Step 4:** 写 verification.md：逐条列出 AC 与对应测试名、命令输出摘要、浏览器走查结论。注明 Caddy 健康剔除（AC-025-03）只能在 TEST 环境验证，需负责人授权发布后补充。
- [ ] **Step 5:** 请求代码审查（superpowers:requesting-code-review）。归档顺序按 proposal：`result-sync-db` → `sync-rule-delete-tenant-select` → `sync-query-api`，归档需另行确认。

---

## AC 覆盖表

| AC | 任务 |
|---|---|
| 016-01/02 | 5 |
| 016-03 | 10 |
| 016-04 | 5、11、13 |
| 016-05 | 5、11 |
| 017-01 | 6、16 |
| 017-02 | 6、10 |
| 017-03 | 6、10 |
| 018-01 | 13 |
| 018-02/03/04 | 8、13 |
| 019-01/02/04 | 10 |
| 019-03 | 9 |
| 020-01/03 | 10 |
| 020-02 | 8、10 |
| 021-01/03 | 11 |
| 021-02 | 13 |
| 021-04 | 10 |
| 022-01 | 7 |
| 022-02 | 13 |
| 022-03 | 7、11 |
| 023-01 | 7、17 |
| 023-02 | 7 |
| 023-03 | 13 |
| 024-01 | 12 |
| 024-02 | 10 |
| 024-03 | 4、12、18 |
| 025-01 | 3、15 |
| 025-02 | 13 |
| 025-03 | 14、15、19（TEST） |
| 026-01 | 13、14 |
| 026-02 | 14 |
| 026-03 | 14、18 |
| 027-01/02 | 16 |
| 027-03 | 17、18 |
| 027-04 | 4、7、17、18 |
