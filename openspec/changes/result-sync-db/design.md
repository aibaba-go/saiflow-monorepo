# Design: 正式业务数据同步到同步库

## Context
- 动机与范围见 proposal.md，行为契约见 `specs/result-sync/spec.md`。
- 正式业务数据的产生点：`result_service` 确认后调用 `review_service.on_confirm`（层级 0 直接置 `CONFIRMED` + `official_at`，`review_service.py:62`），以及最终级复核通过（`review_service.py:353`）。唯一的撤销点是 `job_service.delete_results`（`job_service.py:424`），它清空 `official_at` 并删除结果版本。
- 结果存于 `result_versions.structured`（json，`{分组: {字段: 值, 表: [{列: 值}]}}`）；模板由 `result_versions.mapping_id → template_mappings.template_id/template_version_id` 得到，`mapping_id` 为空即通用结果。分组、字段、表、列的 key 都符合 `^[a-z][a-z0-9_]{0,63}$`（`ocr/templates/schema.py:18`），字段带类型（string / integer / decimal / amount / date 等）。
- `ocr/templates/normalize.py` 已有日期（日月年，泰历 ≥2400 年 −543）与数值（去千分位、空白、฿ / บาท / THB）的规范化；人工核验后的值也可能未规范，同步时需再按配置与目标列类型处理。
- 现有部署：一个 `postgres:18` 容器、业务库 `saiflow`（schema `saiflow_v3`），账号由 `scripts/deploy/db-roles.sql` 每次部署幂等创建；后台进程模式见 `saiflow-be-ocr` / `saiflow-be-reminders`（同一镜像，`python -m app.cli <loop>`）。
- 后端已有 `psycopg`（外部连接）、`sqlglot`（报表 SQL 校验）与数据源口令加密（`data_source_security.py`：AES-GCM，密钥 `DATA_SOURCE_KEY`，附加数据绑定用途）。
- `data_source_connection.resolve_target` 会拒绝平台数据库主机，因此同步库连接需要单独的检查（D8）。

## Goals / Non-Goals
**Goals:** 确认事务内只多一次小插入；同步失败与确认完全解耦；同步幂等、可重放；同步库与业务库、各同步库之间权限隔离；同步库与参数全部可在界面配置，支持多个同步库；运营不写代码也能完成常见映射，写 SQL 时不需要解析 JSON；每一步配置都有提示与样例。

**Non-Goals:** 多实例并行消费、精确一次的跨库分布式事务、同步库 DDL 管理、数据库与账号管理、自动清理同步记录。

## Decisions

### D1 同步库与账号：默认库 + SQL 模板
- 新增 `scripts/deploy/sync-db.sql`，psql 变量 `sync_db`、`sync_user`，口令用 `\getenv sync_password SYNC_DB_PASSWORD` 读取（不出现在命令行）。脚本幂等：
  - `SELECT 'CREATE DATABASE …' WHERE NOT EXISTS (…) \gexec`（`CREATE DATABASE` 不能放在 DO 块中）；
  - 账号 LOGIN，`NOSUPERUSER NOCREATEDB NOCREATEROLE`，`CONNECTION LIMIT 5`；
  - `REVOKE CONNECT, TEMPORARY ON DATABASE <sync_db> FROM PUBLIC`，再 `GRANT CONNECT, TEMPORARY` 给该账号（`TEMPORARY` 供 D6 内置视图使用）；每个同步库只允许自己的写入账号与 DBA 另授权的只读账号连接；
  - `\connect <sync_db>`：`REVOKE CREATE ON SCHEMA public FROM PUBLIC`；对 `public` 中现有表授予 `SELECT, INSERT, UPDATE, DELETE`，并用 `ALTER DEFAULT PRIVILEGES FOR ROLE <POSTGRES_USER> IN SCHEMA public` 覆盖以后新建的表；序列授予 `USAGE, SELECT`。
- `db-roles.sh` 每次部署用该模板创建默认同步库 `saiflow_sync` 与 `saiflow_sync_writer`（口令 `SYNC_DB_PASSWORD`，来自服务器 `.env` 与 GitHub Secrets）。
- `db-roles.sql` 另执行 `REVOKE CONNECT ON DATABASE saiflow FROM PUBLIC`，并给迁移、业务、报表账号显式 `GRANT CONNECT`（迁移与业务账号已经有，报表账号要补上）。
- 新增同步库：部署文档给出在服务器上执行同一模板的命令（设置 `SYNC_DB_PASSWORD` 后运行 `psql -v sync_db=… -v sync_user=… -f sync-db.sql`），之后平台管理员在界面添加。应用不读取 `SYNC_DB_PASSWORD`。
- 目标表默认放在 `public`，由 DBA 用 `POSTGRES_USER` 建表（可使用界面的建表建议，D9）。使用其他 schema 时由 DBA 按相同方式授权；连接检查确认账号在该 schema 上没有 `CREATE`。
- 也可以添加其他服务器上的 PostgreSQL，但前提是其主机在部署配置 `DATA_SOURCE_ALLOWED_HOSTS` 中；账号由对方 DBA 按同样权限创建。
- 备选方案：
  - 业务库中另建 schema：备份、负载与权限都不隔离，负责人要求独立库，不采用；
  - 界面中执行建库建账号：需要超级用户凭据进入应用，不采用。

### D2 业务库新增表：同步库、规则、记录与状态
在业务库 `saiflow_v3` 新增 5 张表（只新增，不改现有表）：

| 表 | 作用 |
|---|---|
| `sync_targets` | 同步库：`name`（唯一）、`description`、`host`、`port`、`database`、`schema`、`username`、`password_cipher`、`ssl_mode`、`status`（ENABLED/DISABLED）、`revision`、`last_check jsonb`（最近一次测试的时间、版本与每项检查结果）、创建与修改人 |
| `sync_rules` | 当前规则：名称、说明、`target_id`（创建后不可改）、`template_id`、`tenant_id?`、`status`（ACTIVE/PAUSED/DISABLED）、`version`、`config jsonb`（D5）、`revision`、创建与修改人 |
| `sync_rule_versions` | 每次保存的不可变快照（`rule_id, version, config, created_by_admin_id, created_at`），用于追溯同步记录引用的版本 |
| `sync_events` | 同步记录：`job_id, tenant_id, target_id, rule_id, trigger`（CONFIRM / RESULT_DELETED / RETRY / BACKFILL / RECORD_DELETE）、`action`（WRITE / REVOKE / PURGE / NONE，PURGE 在登记时确定，其余在处理时确定）、`rule_version`、`status`（PENDING/RETRYING/SUCCEEDED/FAILED）、`attempts`、`next_attempt_at`、`step_rows jsonb`（每步写入 / 删除行数）、`duration_ms`、`last_error jsonb`、`write_intents jsonb`（去重的写入尝试：规则版本与六项来源身份，不含口令或结构化载荷）、`note`、`created_at`、`finished_at` |
| `sync_states` | `(job_id, rule_id)` 主键：当前已同步到同步库的事实，含 `target_id`、`rule_version`、`tenant_id`、`tenant_name`、`file_name`、`template_code`、`template_version` 与 `synced_at`；供撤销与删除记录时判断“曾同步过”、选择该版本的删除方式并提供 `sys.` 值 |

- 运行设置存在现有 `system_settings`（key `sync.runtime`），不新建表（D8）。
- `sync_service.on_official(db, job, version)` 在两个产生点、`sync_service.on_results_deleted(db, job)` 在 `delete_results` 中调用。两者都在同一事务里插入事件并执行 `SELECT pg_notify('saiflow_sync', '')`；NOTIFY 在提交时才会发出，回滚就不发。
- 匹配规则：`status IN (ACTIVE, PAUSED)`、`template_id` 相等、`tenant_id IS NULL OR = job.tenant_id`；与同步库是否启用无关（停用期间事件保持待处理）。
- 撤销登记：取 `sync_states` 中该任务的所有规则。
- 删除同步库：有任一规则引用即 409；否则删除该行（相关记录已不可能存在未处理事件）。
- 索引：`sync_events (status, next_attempt_at)` 部分索引（仅 PENDING/RETRYING）、`(rule_id, created_at)`、`(target_id, created_at)`、`(job_id, rule_id)`。
- 备选方案：
  - 按 `official_at` 水位轮询：事务提交顺序与时间戳不一致时会漏数，删除结果也难表达，不采用；
  - 逻辑复制 / Debezium：单机运维过重，不采用。

### D3 按当前状态对账，删除记录是屏障
- 事件只是“该任务该规则需要对账”的信号。WRITE / REVOKE 处理时重新读取任务：
  - 是 `CONFIRMED` 且 `confirmed_version_id` 存在，执行 WRITE：按步骤逆序删除，再按顺序写入（D5、D6），全部在同步库一个事务内；
  - 否则若 `sync_states` 存在，执行 REVOKE：撤销方式为 DELETE 时，按 `sync_states.rule_version` 对应的配置逆序删除；KEEP 时不动同步库，只删除 `sync_states`；
  - 都不满足时标为 SUCCEEDED，`action` = NONE，`note` = “无需处理”。
- PURGE（删除同步记录，D7）：若 `sync_states` 存在，按其版本配置逆序删除（与撤销方式无关）并提交同步库事务；随后在业务库一个事务里删除该对中 `id ≤` 本事件的全部 `sync_events` 与 `sync_states`。失败时按运行设置重试，用尽后 FAILED，记录全部保留。
- 同一 `(job, rule)` 按 `id` 顺序处理。连续的 WRITE / REVOKE 事件合并：处理最早一条，同一轮把其后、下一个 PURGE 之前的待处理事件标为 SUCCEEDED 并注明“已合并”。PURGE 不与其他事件合并。
- 写入同步库前，先提交事件的 `write_intents`（尝试规则版本与六项来源身份），状态仍为 PENDING；随后重新锁定任务、重新读取确认结果。同步库事务提交后才更新 `sync_states` 与成功状态。若中途崩溃后结果仍正式，幂等重写；若结果已删除，即使尚无 `sync_states`，也按持久写入意图清理可能已提交的数据。结果删除登记覆盖有成功状态或未完成写入意图的规则；没有写入尝试的任务仍不登记撤销。
- 撤销只清理成功状态及未完成 / 失败事件的写入意图；PURGE 清理屏障前所有记录的写入意图，按各自不可变版本和来源身份在同一目标事务中删除。较早的未到期重试阻止同对后续事件；失败终态的 PURGE 也保持屏障，直到管理员重试原删除事件。

### D4 同步进程 `saiflow-be-sync`
- 同一镜像，命令 `python -m app.cli sync-worker-loop`；不注入任何同步库口令，只注入业务库连接与 `DATA_SOURCE_KEY`。
- 每轮开始时读取运行设置（D8）；总开关关闭时本轮不处理，事件保持 PENDING。
- 单实例串行处理：中小企业规模下每条同步约几十毫秒，足够用；同时不需要分布式锁就能保证同对顺序。
- 业务库连接：SQLAlchemy `pool_size=2`。另有一条 asyncpg 连接执行 `LISTEN saiflow_sync`；收到通知立即处理，否则按轮询间隔轮询。
- 取事件：`status IN (PENDING, RETRYING) AND next_attempt_at <= now()`，规则为 ACTIVE（PURGE 不受规则状态限制），同步库为 ENABLED；按 `trigger = 'BACKFILL'`、`id` 排序，补数排在最后；使用 `FOR UPDATE SKIP LOCKED`，每轮最多 100 条。
- 同步库连接：按 `target_id` 缓存常驻 psycopg 连接；`sync_targets.revision` 变化、同步库停用或连接断开时关闭并重建。某个同步库连接失败只让该库的事件进入重试，不影响其他库。会话参数：`statement_timeout` = 单条语句超时、`lock_timeout=3000`、`search_path` = 配置的 schema、`idle_in_transaction_session_timeout` = 单条同步超时 + 5 秒。整条同步包在 `asyncio.timeout(单条同步超时)` 中。
- 重试间隔：`min(首次间隔 × 2^(n−1), 最大间隔)`，n 为第几次重试；默认 10 秒起，至 2 小时封顶，共 8 次，用尽后标为 FAILED。
- `last_error`：`{step, column?, row_no?, sqlstate?, message}`，消息截断到 1000 字符，并去掉可能出现的连接参数与口令。
- 同步记录不做任何自动清理。

### D5 规则配置与字段映射
规则 `config` 的完整结构：

```jsonc
{
  "revoke": "DELETE",                 // DELETE | KEEP（只影响删除结果时）
  "steps": [                          // 1..10 个，按数组顺序写入、逆序删除
    {
      "key": "header",                // 步骤标识 ^[a-z][a-z0-9_]{0,31}$，规则内唯一
      "name": "PO 表头",
      "table": "po_header",           // 同步库所配置 schema 中的现有表
      "mode": "FIELDS",               // FIELDS | SQL
      // —— FIELDS ——
      "grain": {
        "kind": "DOCUMENT",           // DOCUMENT | LINE
        "table": null,                // LINE 必填：明细表 "分组.表"
        "skip_empty_rows": true,      // LINE：已映射的 row.* 来源全空则跳过
        "require_column": null        // LINE：仅当该明细列非空时写入，如 "sku"
      },
      "write": "REPLACE",             // REPLACE | UPSERT
      "link_column": "saiflow_job_id",// 必填，必须映射为 sys.job_id
      "row_no_column": null,          // LINE + UPSERT 必填，必须映射为 sys.row_no
      "columns": [ /* 列映射，见下 */ ],
      // —— SQL（D6）——
      "sql": null                     // { "write": "...", "delete": "...", "delete_before_write": true, "on_type_error": "FAIL" }
    }
  ]
}
```

列映射：

```jsonc
{
  "column": "vendor",                 // 目标列
  "source": { "kind": "concat",       // field | row | sys | const | concat
    "parts": [ {"kind": "field", "path": "vendor.name"},
               {"kind": "const", "value": " / "},
               {"kind": "field", "path": "vendor.branch"} ],
    "skip_empty": true },             // concat：跳过空值片段及紧随其后的常量分隔片段
  "transforms": [ {"op": "trim"}, {"op": "upper"} ],
  "default": null,                    // 转换后为空时使用；仍为空写 NULL
  "on_error": "FAIL"                  // FAIL | NULL
}
```

- 来源：
  - `field` 的 `path` 为 `分组.字段`（表头）；在明细粒度中也可引用表头字段，例如每行都带 PO 号。
  - `row` 的 `path` 为明细列 key，只能在明细粒度使用。
  - `sys` 的 `name` 为 spec 中列出的系统变量。
  - `const` 的 `value` 为字符串、数字或布尔。
- 转换（按顺序作用于文本，再做最终类型转换）：

| op | 参数 | 作用 |
|---|---|---|
| `trim` | – | 去首尾空白，并把连续空白压成一个 |
| `upper` / `lower` | – | 大小写 |
| `replace` | `find`, `with` | 文本替换（字面量，不支持正则） |
| `left` | `n` (1–1000) | 截取前 n 个字符 |
| `prefix` / `suffix` | `text` | 非空时加前缀 / 后缀 |
| `map` | `values`（≤200 项），`else`：`keep` \| `null` \| `{"value": …}` | 值对照表，精确匹配（先 trim） |
| `number` | – | 去千分位、空格与货币符号（฿ บาท $ € THB 等），括号负数转为负数 |
| `round` | `places` (0–6) | 十进制四舍五入（ROUND_HALF_UP） |
| `date` | `order`：`DMY`（默认）\| `MDY` \| `YMD` | 解析日期；年份 ≥2400 视为泰历减 543 |

- 最终类型转换按目标列 `data_type`（与 D6 视图、参数共用一个模块 `app/sync/values.py`）：
  - 文本类：`str`，超过 `character_maximum_length` 时失败；
  - 整数类：`int`（先按 `number` 清理，带非零小数则失败）；
  - `numeric`：`Decimal`（先按 `number` 清理），超出精度时失败；
  - `real` / `double precision`：`float`；
  - `date`：未配置 `date` 转换时按 DMY 解析；`timestamp` / `timestamptz`：ISO 8601，无时区按 Asia/Bangkok；
  - `boolean`：true/false/1/0/yes/no/是/否（不区分大小写）；
  - `json` / `jsonb`：原值序列化。
  - 其他类型的列不能被映射（保存时返回 422）。
- 失败时按 `on_error`：`FAIL` 使整条同步失败，错误记录步骤、列、行号与原值（原值截断到 100 字符）；`NULL` 写入 NULL 并继续。
- 保存与执行时都从 `information_schema.columns` 与 `pg_index` 读取目标表的列和唯一约束（API 与进程各按 `target_id` 缓存 60 秒）。保存校验：
  - 目标表、列存在，类型受支持；同一列不重复映射；
  - 来源在模板当前版本中存在（`row` 来源属于所选明细表）；
  - `link_column` 映射为 `sys.job_id`；LINE + UPSERT 时 `row_no_column` 映射为 `sys.row_no`；
  - UPSERT 时存在恰好覆盖 `(link_column)` 或 `(link_column, row_no_column)` 的唯一约束，否则 422 并给出 `ALTER TABLE … ADD UNIQUE (…)`；
  - 不可空、无默认值的列必须被映射（只提示警告，不阻止保存，因为来源可能总有值）。
- 执行（标识符一律用 `psycopg.sql.Identifier`，值一律绑定参数）：
  - REPLACE：删除 = `DELETE FROM s.t WHERE link = %s`；写入 = `executemany INSERT`。
  - UPSERT + DOCUMENT：写入前不删除；写入 = `INSERT … ON CONFLICT (link) DO UPDATE SET <已映射列> = EXCLUDED.<列>`。
  - UPSERT + LINE：写入 = 同上，冲突键为 `(link, row_no)`；之后 `DELETE FROM s.t WHERE link = %s AND row_no > %s`（行数）。
  - 撤销与删除记录：两种方式都按 `DELETE … WHERE link = %s`。
- 错误信息统一带 `code`、`location`（如 `steps[1].columns[3]`）、`message` 与 `fix`（修复建议），由 i18n 文案渲染（D9）。

### D6 SQL 方式：内置视图与参数
- `sql`：`{write, delete, delete_before_write: true, on_type_error: FAIL | NULL}`，`write` 与 `delete` 必填，每条不超过 20000 字符。`delete` 在写入前（`delete_before_write` 为真时）、撤销与删除记录时执行。
- **内置视图**（实现为会话临时表 `CREATE TEMP TABLE … ON COMMIT DROP`，用户称为“内置视图”）：
  - 每次执行 SQL 步骤前，在同步库同一事务中创建并填充：
    - `src_document`：一行。列 `分组__字段`（每个表头字段）与 `sys__变量`（每个系统变量，`sys__row_no` 除外）；
    - `src_分组__表`：每张明细表一个，每个明细行一行。列 `sys__job_id`、`sys__row_no`（全空行跳过后从 1 连续编号）与每个明细列 key。
  - 类型：模板字段 integer → `bigint`，decimal / amount → `numeric`，date → `date`，其他 → `text`；`sys__tenant_id` `bigint`、`sys__template_version` / `sys__row_count` `integer`、`sys__confirmed_at` / `sys__official_at` / `sys__synced_at` `timestamptz`、其余 `text`。取值复用 `app/sync/values.py`（数值清理、DMY + 泰历）；无法转换时按 `on_type_error` 失败或写 NULL。
  - 填充用参数化 `INSERT`（`executemany`），值从不进入 SQL 文本。
  - 名称超过 63 字符时截断并加 `_` + 6 位哈希；编辑器显示实际名称。
  - 临时表在 `pg_temp` 中，事务结束即删除；同步账号需要 `TEMPORARY` 权限（D1 已授予，D8 检查）。
  - 撤销与删除记录时，`src_document` 只填 `sys__job_id`、`sys__tenant_id`、`sys__tenant_name`、`sys__file_name`、`sys__template_code`、`sys__template_version`（取自 `sync_states`），明细视图为空。
  - 每次同步只为该规则用到的视图建表（按 SQL 中出现的视图名），避免多余开销。
- **参数**（可选，与视图混用）：`:名称` 或 `:名称|类型`。
  - 名称：`分组.字段`、`sys.变量`（`sys.row_no` 除外）；若模板中有名为 `sys` 的分组，用 `doc.分组.字段` 引用。SQL 步骤不逐行执行，`row.列` 返回 422 并提示改用明细视图。
  - 类型：`text`（默认，以 unknown 类型传入，由上下文推断）、`int`、`number`、`date`、`timestamp`、`bool`、`json`；转换与 D5 最终类型转换一致；转换失败使同步失败。
  - 占位符识别：词法扫描跳过单引号与双引号字符串、`E''`、`$tag$` 美元引号、`--` 与 `/* */` 注释，`::` 不视为参数起点，匹配 `:[a-z_][a-z0-9_]*(\.[a-z_][a-z0-9_]*)*(\|[a-z]+)?`。占位符替换为 `%(pN)s`，其余的 `%` 转义为 `%%`。
- 用 `sqlglot.parse(…, read="postgres")` 校验：
  - 恰好 1 条语句，根节点为 Insert/Update/Delete/Merge；
  - 不含 `exp.Command`、事务语句、`COPY` 或数据修改型 CTE；
  - 写入对象不是 `src_*` 内置视图；所有 `exp.Table` 的 schema 为空或等于配置的 schema，或者是本模板可用的内置视图；`pg_catalog` 以外带 schema 前缀的函数被拒绝；
  - 引用了模板中不存在的视图或视图列时返回 422 并列出可用名称；
  - 删除 SQL 只允许 `sys.` 参数与 `src_document` 的 `sys__` 列；
  - 写入 SQL 不是 `ON CONFLICT` / MERGE 且 `delete_before_write` 为假时返回警告（重复写入风险）；
  - 错误返回 `{location: "steps[i].sql.write", line, column, code, message, fix}`，编辑器据此定位。
- 真正的安全边界是 D1 的账号权限、D8 的连接检查与超时，SQL 解析只是保存时给出友好提示。

### D7 管理接口
- 接口位于 `/api/v1/admin/sync`，使用 `get_admin` 与 CSRF 依赖，风格与 `admin_data_sources` 一致：
  - 同步库：`GET/POST /targets`、`GET/PUT/DELETE /targets/{id}`（带 `revision`）、`POST /targets/{id}/status`、`POST /targets/test`（请求体为草稿，可带 `id` 以沿用已保存口令）、`GET /targets/defaults`（默认同步库的主机、库名与用户名，供“使用默认同步库”预填）；
  - `GET/PUT /settings/runtime`（带 `revision`）；
  - `GET /targets/{id}/tables`、`GET /targets/{id}/tables/{name}`：表、列（类型、可空、默认值）与唯一约束；
  - `GET /templates/{id}/sources`：模板当前版本的可用来源（表头字段、明细表与列、系统变量）与内置视图定义（视图名、列名、类型）；
  - `GET /templates/{id}/sample-jobs`：该模板最近 50 份正式业务数据任务；`GET /templates/{id}/sample-jobs/{job_id}`：该任务的来源样例值与内置视图内容；
  - `GET /templates/{id}/ddl-suggestion`：建表建议（D9），只返回文本；
  - `GET/POST /rules`、`GET/PUT /rules/{id}`（带 `revision`）、`POST /rules/{id}/copy`（可选新的 `target_id`）、`POST /rules/{id}/status`、`GET /rules/{id}/versions`；
  - `POST /rules/presets`：按模板、预设与各步骤目标表生成规则草稿（D9），不保存；
  - `POST /rules/sql-example`：按模板、目标表与可选明细表生成写入与删除 SQL；
  - `POST /rules/validate`：只校验草稿，返回错误与警告；
  - `POST /rules/preview`：草稿 + 样例任务，返回每列的原值、转换后的值或失败原因，不连接同步库；
  - `POST /rules/dry-run`：草稿 + `job_id`；
  - `POST /rules/{id}/backfill`；
  - `GET /events`（筛选、分页）、`POST /events/retry`（`ids`）、`POST /events/delete`（`ids`，或 `filter: {target_id?, rule_id?, status: SUCCEEDED|FAILED|FINISHED, before}`；`preview: true` 只返回记录数、任务数与同步库，供确认对话框）。
- 没有启用的同步库时 `POST /rules` 与 `/rules/presets` 返回 409；所选同步库停用时试运行与补数返回 409。
- 删除记录：一个事务内按范围求出 `(job, rule)` 对，`SELECT … FOR UPDATE` 该对的全部事件；有任一为 PENDING/RETRYING 即 409。否则为每对插入一条 `trigger = RECORD_DELETE`、`action = PURGE` 的事件并 NOTIFY，返回记录数与任务数（202）。界面随后轮询这些 PURGE 事件，全部成功后提示完成，失败的显示原因与“重试删除”。
- 同步库、运行设置、规则的保存与状态变更、补数、重试、删除记录都写操作日志（`target_type` 分别为 `sync_target`、`sync_runtime`、`sync_rule`、`sync_events`）。
- 试运行在 API 进程中用所选同步库执行 `BEGIN … ROLLBACK`，`statement_timeout` 取运行设置，每步最多展示 50 行，并发限 2；返回每步的 SQL 文本（参数以占位显示）、参数值、内置视图内容、影响行数与错误。
- `GET /api/v1/admin/sync/overview` 返回失败记录数、记录总数、总开关状态与各同步库的最近检查状态，供健康页与数据同步页复用；进程将连接成功 / 失败写入 `sync_targets.last_check`，限每分钟一次。

### D8 运行设置与同步库安全
- `system_settings` 的 `sync.runtime`：`{enabled, poll_seconds, max_retries, retry_first_seconds, retry_max_seconds, job_timeout_seconds, statement_timeout_seconds, backfill_max_days, backfill_max_jobs, revision, updated_by_admin_id}`；未保存时使用 spec 中的默认值。
- 口令加密：把 `data_source_security` 中的 AES-GCM 加解密提取为按用途传入附加数据的内部函数，数据源保持原有 `tenant:{t}/source:{s}`，同步库使用 `sync:target:{id}`（新建时先分配 id 再加密）；密钥同为 `DATA_SOURCE_KEY`。密钥缺失时同步库接口返回 503（与数据源一致）。口令为空表示沿用已保存的密文；用户名改变且口令为空时，用已保存的口令做检查。已有规则引用时，主机、端口、数据库与 schema 不可原地改变（409 并列出引用规则）；界面锁定这四项并提示新增同步库、复制规则，防止旧版本撤销/PURGE 被重定向到另一物理位置。没有规则引用时仍允许更改连接位置并重新测试。
- 连接检查（测试与保存都执行，任一失败返回 422 及原因代码；结果逐项返回给界面）：
  1. 主机：等于 `db_host`，或在 `DATA_SOURCE_ALLOWED_HOSTS` 中；解析后的地址再经 `allowed_address(explicitly_allowed=True)` 过滤；
  2. 数据库名不等于 `db_name`；且不与另一个同步库的主机、端口、数据库、schema 完全相同；
  3. 能连接（`connect_timeout=5`），并读取 `version()`、`current_user`；
  4. `pg_roles` 中当前账号 `rolsuper`、`rolcreaterole`、`rolcreatedb` 都为 false；
  5. `has_database_privilege(current_database(), 'CREATE')` 与 `has_schema_privilege(schema, 'CREATE')` 都为 false，`has_schema_privilege(schema, 'USAGE')` 与 `has_database_privilege(current_database(), 'TEMPORARY')` 都为 true；
  6. 用同一凭据连接 `db_name` 必须失败。
- `ssl_mode`：`disable`（仅允许主机为 `db_host` 的内网连接）、`require`、`verify-full`。
- 与 AGENTS.md 规则 7 的关系：负责人 2026-12-02 决定同步库口令在界面填写、加密存于业务库。新增 `docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md`，记录“报表数据源与同步库口令由平台管理员或组织管理员在界面填写，AES-GCM 加密存于 PostgreSQL，密钥只在环境变量”的例外，并修订 AGENTS.md 规则 7 引用 ADR-011。口令不出现在接口响应、日志、操作日志与同步记录中。

### D9 配置引导与样例（web-admin）
使用 Ant Design 与 STD-008，中英文 i18n。原则：每个选项都用业务语言命名并配一句说明与一个例子；默认值即推荐值；先给能用的草稿，再让人调整；任何时候都能看到“用这份样例任务会写成什么”。

1. **同步库**
   - 列表：名称、主机 / 库 / schema、状态、最近检查（成功 / 失败与时间）、引用的规则数。空状态显示“添加默认同步库”主按钮与“新增其他同步库”的部署文档链接。
   - 编辑：“使用默认同步库”一键预填；每个字段下方有说明与示例（如 schema：“目标表所在的 schema，一般为 public”）；“测试连接”逐项显示 D8 的 6 项检查（通过 / 失败与原因、修复建议）；测试通过后才能保存。

2. **运行设置**：总开关与各参数，每项显示范围、默认值与一句影响说明（如“首次重试间隔：同步失败后等待多久重试，之后每次翻倍”），提供“恢复默认值”。

3. **新建规则向导**（规则列表“新建规则”进入；编辑已有规则时直接进入第 3 步）
   - 第 1 步 选择同步库与模板：模板下拉显示编码、名称与当前版本；可选限定租户；右侧显示模板结构预览（表头字段与明细表）。
   - 第 2 步 选择预设（卡片，带示意图）：
     - “表头一行”：1 个步骤，每份单据一行；
     - “表头 + 明细”：2 个步骤，表头每份单据一行，明细每个明细行一行（模板有多张明细表时选择一张）；
     - “只要明细”：1 个明细步骤；
     - “空白”：自己添加步骤。
     - 选择方式：“字段映射（推荐）”或“SQL（高级）”。
     - 同时为每个步骤选择目标表；目标表还没建时可点“生成建表 SQL 建议”。
     - 系统据此调用 `/rules/presets` 生成草稿：目标表、行粒度、明细表、写入方式“替换”、关联列（名为 `saiflow_job_id` / `job_id` 的列）、行号列（`row_no`）与按名称自动匹配的列。
   - 第 3 步 配置步骤（编辑器主体，见下）。
   - 第 4 步 试运行：默认选中最近一份样例任务；按步骤显示将写入的行（表格）或 SQL、参数、内置视图内容、影响行数与错误；失败时“跳到出错位置”。
   - 第 5 步 保存：显示检查清单（同步库连接正常、目标表存在、不可空列都已映射、最近一次修改后已试运行成功），未完成项只提示不阻止；可选“保存并启用”或“保存为暂停”。

4. **步骤编辑器**
   - 顶部“样例任务”选择器（最近 50 份该模板的正式业务数据任务，或输入任务 ID），选择后所有来源与预览显示样例值。
   - 步骤列表：卡片可新增、删除、拖动排序；卡片标题显示“步骤 1 · PO 表头 → po_header · 每份单据一行”。
   - 字段映射表格：
     - 列为“目标列（类型、可空、主键 / 唯一标记） | 来源 | 样例原值 | 转换 | 预览值 | 默认值 | 转换失败”；
     - 来源用级联选择（表头字段 / 明细列 / 系统变量 / 常量 / 拼接），每项显示字段中文名、key 与样例值；
     - 拼接用片段列表编辑，实时显示拼接结果；
     - 转换为可排序的标签；点击“+ 转换”出现带说明与示例的菜单（如“数值清理：฿1,234.50 → 1234.50”），并按目标列类型推荐（数值列推荐“数值清理”，日期列推荐“日期”）；
     - 预览值实时调用 `/rules/preview`；失败显示红色原因；
     - 顶部操作：“按名称自动匹配”“只显示已映射列”“清空未保存修改”；必填但未映射的列标黄；
     - 写入方式用单选并附说明：“替换：每次先删除该单据的旧行再写入”“更新：只改映射的列，保留下游系统写入的其他列（目标表需要唯一约束）”。
   - SQL 编辑器：
     - 带行号与语法高亮；
     - 左侧“内置视图”面板：每个视图可展开看列、类型与样例值，“查看样例数据”显示该样例任务的视图内容；点击列名插入；
     - “生成示例 SQL”按目标表与视图生成写入 SQL 与删除 SQL（同名列自动对应，未对应的目标列以注释列出）；
     - 片段菜单：写入表头、写入明细、按键更新（`ON CONFLICT … DO UPDATE`）、删除；
     - 下方实时校验（防抖调用 `/rules/validate`），错误定位到行列并显示修复建议；
     - “写入前先执行删除 SQL”开关附说明：“开：每次重写该单据的全部行；关：写入 SQL 自己处理重复（如 ON CONFLICT），保留下游列”。
   - 每个配置项旁有“?”提示，内容来自 i18n 文案；常见错误（缺唯一约束、列类型不支持、来源不存在、引用视图列拼错）都给出修复方法。

5. **建表建议**（`/templates/{id}/ddl-suggestion`）：按模板生成表头表（`saiflow_job_id text PRIMARY KEY`、`tenant_id bigint`、各表头字段按类型映射：integer → bigint、decimal → numeric、amount → numeric(18,2)、date → date、其他 → text、`official_at timestamptz`）与每张明细表（`saiflow_job_id`、`row_no int`、各列，`PRIMARY KEY (saiflow_job_id, row_no)`）的 `CREATE TABLE`，提供复制按钮与“交给 DBA 执行，系统不会执行”的提示。

6. **同步记录**：筛选（同步库、规则、状态、任务 ID、租户、时间），表格支持多选；详情显示每步行数与错误（步骤、列、行号、原值）；操作：重试、删除选中、按条件删除。删除对话框调用 `preview: true` 显示“将删除 N 条记录，并删除同步库 X 中 M 个任务的数据；SaiFlow 中的结果不受影响，仍是正式业务数据的任务可用补数重新写入”，确认后显示进度与失败项。

7. **规则列表**：名称、同步库、模板、租户、步骤数、状态、版本、最近成功 / 失败时间、失败数；操作：编辑、复制（可换同步库）、暂停 / 恢复、停用、补数（日期范围选择器显示上限）、查看版本。

## 配置示例：Purchase Order 表头与明细

目标表（DBA 在 `saiflow_sync.public` 中建好，可由建表建议生成后调整）：

```sql
CREATE TABLE po_header (
  saiflow_job_id text PRIMARY KEY,
  tenant_id      bigint NOT NULL,
  po_no          varchar(50) NOT NULL,
  order_date     date,
  vendor         varchar(200),
  total_amount   numeric(14,2),
  pay_status     char(1),
  official_at    timestamptz NOT NULL,
  erp_status     text                -- 下游服务维护
);
CREATE TABLE po_lines (
  saiflow_job_id text NOT NULL,
  row_no         int  NOT NULL,
  po_no          varchar(50),
  sku            varchar(50) NOT NULL,
  qty            numeric(12,3),
  unit_price     numeric(14,2),
  PRIMARY KEY (saiflow_job_id, row_no)
);
```

### 方式一：字段映射（预设“表头 + 明细”后调整）
- 规则：同步库“默认同步库”，模板 Purchase Order，撤销方式“删除已写入的数据”。
- 步骤 1 `header` → `po_header`，每份单据一行，写入方式“更新”（保留 `erp_status`），关联列 `saiflow_job_id`：

| 目标列 | 来源 | 转换 | 默认值 | 转换失败 |
|---|---|---|---|---|
| saiflow_job_id | sys.job_id | | | 同步失败 |
| tenant_id | sys.tenant_id | | | 同步失败 |
| po_no | header.po_no | 去空格、转大写 | | 同步失败 |
| order_date | header.order_date | 日期（日月年） | | 写入 NULL |
| vendor | 拼接 vendor.name + " / " + vendor.branch（跳过空值） | 去空格 | | 同步失败 |
| total_amount | summary.grand_total | 数值清理、保留 2 位 | | 同步失败 |
| pay_status | header.payment | 对照表 Paid→P、Unpaid→U，未命中→NULL | U | 写入 NULL |
| official_at | sys.official_at | | | 同步失败 |

- 步骤 2 `lines` → `po_lines`，每个明细行一行，明细表 `items.goods`，跳过全空行，仅当 `sku` 非空时写入，写入方式“更新”，关联列 `saiflow_job_id`，行号列 `row_no`：

| 目标列 | 来源 | 转换 |
|---|---|---|
| saiflow_job_id | sys.job_id | |
| row_no | sys.row_no | |
| po_no | header.po_no | 去空格、转大写 |
| sku | row.sku | 去空格 |
| qty | row.qty | 数值清理 |
| unit_price | row.unit_price | 数值清理、保留 2 位 |

### 方式二：SQL（内置视图）
该模板的内置视图（编辑器左侧面板显示）：

| 视图 | 列（类型） |
|---|---|
| `src_document` | `header__po_no` text、`header__order_date` date、`header__payment` text、`vendor__name` text、`vendor__branch` text、`summary__grand_total` numeric、`sys__job_id` text、`sys__tenant_id` bigint、`sys__official_at` timestamptz … |
| `src_items__goods` | `sys__job_id` text、`sys__row_no` int、`sku` text、`qty` numeric、`unit_price` numeric |

- 步骤 1 `po_header`，“写入前先执行删除 SQL”关闭（按键更新，保留 `erp_status`）：

```sql
-- 写入
INSERT INTO po_header (saiflow_job_id, tenant_id, po_no, order_date, vendor,
                       total_amount, pay_status, official_at)
SELECT sys__job_id, sys__tenant_id, upper(trim(header__po_no)), header__order_date,
       concat_ws(' / ', vendor__name, vendor__branch),
       round(summary__grand_total, 2),
       CASE header__payment WHEN 'Paid' THEN 'P' ELSE 'U' END,
       sys__official_at
FROM src_document
ON CONFLICT (saiflow_job_id) DO UPDATE
SET po_no = EXCLUDED.po_no, order_date = EXCLUDED.order_date, vendor = EXCLUDED.vendor,
    total_amount = EXCLUDED.total_amount, pay_status = EXCLUDED.pay_status,
    official_at = EXCLUDED.official_at;
-- 删除
DELETE FROM po_header WHERE saiflow_job_id = (SELECT sys__job_id FROM src_document);
```

- 步骤 2 `po_lines`，“写入前先执行删除 SQL”开启：

```sql
-- 写入
INSERT INTO po_lines (saiflow_job_id, row_no, po_no, sku, qty, unit_price)
SELECT l.sys__job_id, l.sys__row_no, upper(trim(d.header__po_no)), trim(l.sku),
       l.qty, round(l.unit_price, 2)
FROM src_items__goods l CROSS JOIN src_document d
WHERE coalesce(trim(l.sku), '') <> '';
-- 删除
DELETE FROM po_lines WHERE saiflow_job_id = :sys.job_id;
```

- 执行顺序：删除按步骤 2 → 1（仅开启“写入前先执行删除 SQL”的步骤），写入按步骤 1 → 2，全部在一个事务中。

## Risks / Trade-offs
- [同一实例上，下游读取占用资源，拖慢业务库] → 同步账号设连接数上限；下游账号由 DBA 设置连接上限并只授予只读权限；在部署文档中说明。
- [默认 `CONNECT TO PUBLIC` 让新账号能连业务库或其他同步库] → D1 对业务库与每个同步库执行 REVOKE，并加入 `db-roles.test.sh` 断言；连接检查第 6 项再兜底。
- [界面配置可把连接改到高权限账号] → D8 检查超级用户、建库建角色、CREATE 权限与业务库连接，任一不满足拒绝保存。
- [口令存在业务库] → AES-GCM 加密，密钥只在环境变量；与数据源做法一致；接口、日志、记录都不含口令；ADR-011 记录该例外。
- [删除同步记录会删除同步库中的数据，误操作影响下游] → 确认对话框显示范围与影响；只能删除成功 / 失败记录；每次写操作日志；仍是正式业务数据的任务可用补数恢复。
- [内置视图使用临时表，频繁建表产生系统目录变动] → 只为用到的视图建表，`ON COMMIT DROP`；每天数千次在 PostgreSQL 自动清理能力之内；若以后成为瓶颈，可改为会话级临时表 `ON COMMIT DELETE ROWS` 复用，不改变 SQL 写法。
- [DBA 修改或删除目标表的列] → 同步失败并给出明确的列错误，健康页可见；修正规则后用补数修复。
- [SQL 方式关闭“写入前删除”且没有 ON CONFLICT 时会重复写入] → 保存时警告；试运行可以暴露。
- [同步记录不自动删除，表持续增长] → 每条约几百字节，按每天数千条计一年约数百 MB；健康页显示记录总数，运营按需删除（注意删除会同时删除同步库数据，旧记录可只删“失败”状态，或保留）。
- [补数挤占实时同步] → 补数排在自动同步之后，单次受运行设置上限约束。
- [单进程串行处理有吞吐上限；某同步库很慢会拖慢其他库] → 每条同步受超时限制，慢库的事件进入退避重试；以后可以按同步库分片为多进程，不改变接口与 spec。
- [跨租户数据集中在同步库中（PDPA）] → 只有平台管理员能配置；示例中映射租户 ID；平台内同步库只在内网可达，不暴露端口；外部主机必须在部署允许列表中。

## Migration Plan
1. 迁移 `0026_result_sync` 新增 5 张表并授权给 `saiflow_v3_app`（与 0003 授权方式一致）；只新增，不改动现有对象。
2. 部署：GitHub Secrets 与服务器 `.env` 新增 `SYNC_DB_PASSWORD`（只给 `db-roles.sh` 建默认账号用）；`db-roles.sh` 先建默认同步库与账号，再执行迁移，再启动 `saiflow-be-sync`。
3. 部署后平台管理员在“数据同步 › 同步库”中点击“使用默认同步库”，填口令、测试并保存，再配置规则。
4. 先在 TEST 环境创建示例目标表并验证；生产使用 TEST 验收过的同一提交。
5. 回滚：在运行设置中关闭总开关，或停止 `saiflow-be-sync`；需要时降级迁移删除 5 张表与 `system_settings` 中的 `sync.runtime`。确认流程中的登记调用随代码回滚移除；同步库及其数据保留。

## Open Questions
- 下游服务读取同步库的账号由谁创建、以何种权限创建：本变更只提供部署文档中的示例 SQL，不纳入自动化。
