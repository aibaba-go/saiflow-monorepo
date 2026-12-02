# Tasks

## 1. 同步库与账号（部署）

- [ ] 1.1 新增 `scripts/deploy/sync-db.sql`（psql 变量 `sync_db`、`sync_user`，`\getenv` 读取 `SYNC_DB_PASSWORD`）：幂等建库与账号，`NOSUPERUSER NOCREATEDB NOCREATEROLE`、`CONNECTION LIMIT 5`；对该库 `REVOKE CONNECT, TEMPORARY … FROM PUBLIC` 后授予该账号；`public` 表 DML、序列 USAGE/SELECT 与默认权限；`REVOKE CREATE ON SCHEMA public FROM PUBLIC`。`db-roles.sh` 用它创建 `saiflow_sync` / `saiflow_sync_writer`；`db-roles.sql` 对 `saiflow` 执行 `REVOKE CONNECT … FROM PUBLIC` 并给业务、迁移、报表账号显式 CONNECT。`scripts/tests/db-roles.test.sh` 断言可重复执行、同步账号不能连接 `saiflow` 与另一个同步库、不能 `CREATE TABLE`、能建临时表（AC-FR-ENTRY-010-01）
- [ ] 1.2 `compose.yaml` 新增 `saiflow-be-sync` 服务（`sync-worker-loop`，注入业务库与 `DATA_SOURCE_KEY`，不注入同步库口令）；`env.example` 与 `docs/deployment/README.md` 补充 `SYNC_DB_PASSWORD`（仅建默认账号用）、部署后在界面添加默认同步库的步骤、用 `sync-db.sql` 新增同步库的命令、DBA 建表与其他 schema 授权方式、下游只读账号示例 SQL；验证 `scripts/tests/compose-config.test.sh` 通过
- [ ] 1.3 `backup.sh` 每天分别导出实例中全部非模板数据库（不含 `postgres`），任一失败不阻止其他；`restore-check.sh` 校验每份备份都能恢复；在 `backup` / `restore-check` 测试中用业务库与两个同步库覆盖 AC-FR-PLAT-006-01、-05，验证测试通过

## 2. 数据模型、设置与文档

- [ ] 2.1 新增模型 `sync_targets`、`sync_rules`、`sync_rule_versions`、`sync_events`、`sync_states` 与迁移 `0026_result_sync`（只新增；授权给 `saiflow_v3_app`；按 design D2 建索引）；验证 `alembic upgrade head` / `downgrade -1` 往返成功，且已有迁移测试通过
- [ ] 2.2 把 `data_source_security` 的 AES-GCM 加解密按用途（附加数据）参数化，数据源行为不变（现有数据源测试全部通过）；新增同步库口令的加解密（`sync:target:{id}`），单元测试覆盖用途或 id 不同时无法解密
- [ ] 2.3 实现 `app/sync/settings.py`：在 `system_settings` 读写 `sync.runtime`（默认值、范围校验、语句超时 ≤ 单条同步超时、`revision` 乐观锁）；单元测试覆盖 AC-FR-ENTRY-010-06 与默认值
- [ ] 2.4 实现 `app/sync/targets.py` 与 `app/sync/connection.py`：同步库增改、停用、删除（被引用时拒绝）、口令留空沿用；design D8 的 6 项连接检查（含重复目标与 TEMPORARY 权限）与 SSL 模式限制，连接与会话参数；用测试 PG 的集成测试覆盖 AC-FR-ENTRY-010-04（业务库、超级用户、有 CREATE 权限的账号、能连业务库的账号、不允许的主机、重复目标）
- [ ] 2.5 新增 `docs/30-design/adr/ADR-011-ui-managed-connection-credentials.md`，修订 `AGENTS.md` 规则 7 引用 ADR-011 并写入版本历史；更新 `docs/30-design/Data-Model.md`（5 张新表、`sync.runtime`、同步库）与 `Architecture.md`（`saiflow-be-sync`、多同步库、数据流、口令存放），写入版本历史；在 `docs/10-product/Glossary.md` 新增“同步库 / 同步规则 / 写入步骤 / 内置视图 / 同步记录”

## 3. 规则校验、渲染与示例生成（纯函数）

- [ ] 3.1 实现可用来源解析：`分组.字段`、`doc.分组.字段`、`row.列`、`sys.*`，缺失时为空值；单元测试覆盖 AC-FR-ENTRY-012-01
- [ ] 3.2 实现 `app/sync/values.py`：转换链（trim、upper/lower、replace、left、prefix/suffix、map、number、round、date）与按目标类型的最终转换（十进制运算、泰历换算、长度与精度检查、默认值、`on_error`）；单元测试覆盖 AC-FR-ENTRY-012-08、-09，以及每个转换的边界值
- [ ] 3.3 实现来源 concat（`skip_empty`）、行粒度（DOCUMENT / LINE、跳过全空行、`require_column`）与每步行渲染；单元测试覆盖 AC-FR-ENTRY-012-02 的渲染部分与 AC-FR-ENTRY-012-04
- [ ] 3.4 实现内置视图定义与取值：`src_document` / `src_分组__表` 的名称（含超长截断加哈希）、列名与类型、行内容（跳过全空行、行号连续）、撤销与删除时只含 `sys__` 值、`on_type_error`；单元测试覆盖 AC-FR-ENTRY-012-12、-13 的取值部分
- [ ] 3.5 实现规则配置校验：步骤数与 key、目标表与列、类型受支持、列不重复、来源在模板当前版本中、关联列 / 行号列、UPSERT 唯一约束（附 `ALTER TABLE … ADD UNIQUE` 修复建议）、不可空列警告；错误带 `location`、`code`、`message`、`fix`；单元测试覆盖 AC-FR-ENTRY-012-05、-18
- [ ] 3.6 实现 SQL 方式：占位符词法扫描（跳过字符串、`E''`、美元引号、注释与 `::`；`|类型`；拒绝 `row.`）、参数类型转换、sqlglot 校验（单条 DML、配置的 schema 与内置视图、不写内置视图、视图与视图列存在、无 COPY / 事务 / 数据修改 CTE、删除 SQL 只用 `sys.` 与 `sys__`、重复写入警告），错误带行列；单元测试覆盖 AC-FR-ENTRY-012-10，以及 AC-FR-ENTRY-012-11 的渲染部分（注入文本只作为参数）
- [ ] 3.7 实现示例生成：预设草稿（表头一行 / 表头 + 明细 / 只要明细 / 空白，按名称自动匹配、关联列与行号列识别）、示例 SQL（写入与删除，未对应列以注释列出）、建表建议 DDL；单元测试覆盖 AC-FR-ENTRY-012-14、-17，并断言生成的示例 SQL 通过 3.6 的校验（AC-FR-ENTRY-012-16 的校验部分）

## 4. 登记（确认事务内）

- [ ] 4.1 实现 `sync_service.on_official`，在 `review_service` 的层级 0 确认与最终级复核通过两处调用：按模板与租户匹配 ACTIVE/PAUSED 规则（不论同步库是否启用），插入事件并 `pg_notify`；通用结果不登记；没有同步库时照常登记；集成测试覆盖 AC-FR-ENTRY-011-02、-04 的登记部分，并验证现有确认与复核测试全部通过
- [ ] 4.2 实现 `sync_service.on_results_deleted`，在 `job_service.delete_results` 中调用，按 `sync_states` 登记撤销；集成测试验证删除未同步过的任务时不登记

## 5. 同步进程

- [ ] 5.1 实现 `app/sync/executor.py`：字段映射 REPLACE / UPSERT（DOCUMENT 与 LINE，含删除多余旧行）、SQL 步骤（按需创建并填充内置视图临时表、写入前删除开关、删除 SQL），多步骤逆序删除、顺序写入、单事务；撤销与 PURGE 的删除；用测试 PG 的集成测试覆盖 AC-FR-ENTRY-012-02、-03、-07、-11、-12、-13（含事务后无 `src_*` 对象）
- [ ] 5.2 实现 `app/sync/worker.py`：每轮读取运行设置、按同步库缓存连接（`revision` 变化或停用时重建）、LISTEN 加轮询、按优先级取事件（跳过停用同步库与非 ACTIVE 规则，PURGE 除外）、按当前状态对账（WRITE / REVOKE / NONE）、PURGE 处理（删除同步库数据后删除该对的记录与 `sync_states`）、合并同对的待处理事件（PURGE 为屏障）；集成测试覆盖 AC-FR-ENTRY-010-03、-05、-10，AC-FR-ENTRY-011-01、-05、-06、-07，以及“没有同步库时登记、添加后补上”
- [ ] 5.3 实现按运行设置的重试退避、FAILED 终态、脱敏的 `last_error`（步骤、列、行号、SQLSTATE）；暂停规则的事件保留，恢复后处理；不做任何自动清理；写入 `sync_targets.last_check`（每分钟最多一次）；集成测试覆盖 AC-FR-ENTRY-011-03、-08、-12，并断言错误中不含口令
- [ ] 5.4 新增 `app.cli sync-worker-run-once` / `sync-worker-loop`（处理 SIGTERM）；CLI 单元测试通过

## 6. 管理接口

- [ ] 6.1 实现同步库接口（列表、增改、停用 / 启用、删除 409、测试逐项结果、默认值预填、读取不回显口令、`revision`、操作日志、密钥缺失 503）与运行设置接口；接口测试覆盖 AC-FR-ENTRY-010-02、-04、-06、-10，以及所有 `/admin/sync` 接口在无平台管理员会话时返回 401（AC-FR-ENTRY-010-08）
- [ ] 6.2 实现表与列（含唯一约束）、模板可用来源与内置视图定义、样例任务列表与样例值、建表建议、预设草稿、示例 SQL、规则增改 / 复制（可换同步库）/ 状态 / 版本列表、草稿校验与预览接口（`revision` 乐观锁、版本快照、操作日志、没有启用的同步库时 409）；接口测试覆盖 AC-FR-ENTRY-010-07、-09，AC-FR-ENTRY-012-14、-15、-17、-18
- [ ] 6.3 实现试运行（所选同步库上 `BEGIN … ROLLBACK`，每步最多 50 行，含内置视图内容，并发 2，返回每步 SQL、参数与数据库错误）；接口测试覆盖 AC-FR-ENTRY-011-13、-14 与 AC-FR-ENTRY-012-16 的试运行部分
- [ ] 6.4 实现同步记录查询（含同步库筛选）、批量重试、删除（按选中或按条件求出任务 + 规则对，处理中 409，`preview` 返回记录数、任务数与同步库，登记 PURGE 事件，写操作日志）、按日期补数（上限取运行设置，写操作日志）；`health_service` 增加失败计数、总开关与各同步库状态；接口测试覆盖 AC-FR-ENTRY-011-08（健康计数）、-09、-10、-11、-15、-16、-17
- [ ] 6.5 重新生成 `packages/api-client`，并更新 `docs/30-design/API-Spec.md`；验证 api-client 类型检查通过

## 7. web-admin 界面

- [ ] 7.1 新增“数据同步”菜单与“同步库”“运行设置”页：同步库列表与空状态引导、“使用默认同步库”、字段说明与示例、测试连接逐项显示检查结果与修复建议、通过后才能保存、口令“已设置，留空不修改”；运行设置的范围、默认值、说明与恢复默认值；补充中英文 i18n；页面测试覆盖保存成功、422、409 与删除被引用同步库的提示
- [ ] 7.2 实现规则列表（同步库、模板、租户、步骤数、状态、版本、最近成功 / 失败、失败数；编辑、复制、暂停 / 恢复、停用、补数、版本）；页面测试通过
- [ ] 7.3 实现新建规则向导（选择同步库与模板含结构预览 → 预设卡片与方式 → 步骤配置 → 试运行 → 保存检查清单）与建表建议对话框；页面测试覆盖 AC-FR-ENTRY-012-14、-17 的界面部分
- [ ] 7.4 实现步骤编辑器：样例任务选择器；可新增 / 删除 / 拖动排序的步骤卡片；字段映射表格（级联来源带样例值、拼接片段实时结果、按类型推荐且带示例的转换菜单、实时预览值与失败原因、未映射必填列标记、“按名称自动匹配”“只显示已映射列”、写入方式说明）；SQL 编辑器（行号、高亮、内置视图面板与样例数据、点击插入、生成示例 SQL、写法片段、实时校验与定位、修复建议、写入前删除开关说明）；页面测试覆盖 AC-FR-ENTRY-012-06、-15、-16、-18 的界面部分与保存成功
- [ ] 7.5 实现试运行面板（按步骤显示行、SQL、参数、视图内容与错误，跳到出错位置）、同步记录页（筛选、多选、详情、重试、删除选中、按条件删除；对话框显示记录数、任务数、同步库与影响说明，之后显示进度与失败项）、补数对话框；健康页显示同步状态、各同步库状态与失败数；页面测试通过
- [ ] 7.6 本地启动 web-admin，在浏览器中走通“添加默认同步库 → 用向导和预设‘表头 + 明细’新建字段映射规则 → 试运行 → 确认一份结果 → 记录成功 → 新建一条 SQL 规则并生成示例 SQL → 试运行 → 删除记录且同步库中的行被删除”，截图存 `./temp/`

## 8. 端到端验证

- [ ] 8.1 在本地 Compose 中按 spec 的全部 AC 进行端到端验证（含 design 中 PO 表头与明细的两种配置示例、两个同步库、同步库停止与恢复、删除结果撤销、补数、删除记录及其失败重试），结果写入 `openspec/changes/result-sync-db/verification.md`
- [ ] 8.2 将 `Requirements-Index.md` 与 EPIC-04 中的 FR-ENTRY-010/011/012 标注为已迁移到 `openspec/specs/result-sync/spec.md`，优先级改为当前版本（负责人 2026-12-02 确认）；验证 `openspec validate result-sync-db --strict` 通过

## Workflow follow-up

- 实施前用 `superpowers:writing-plans` 生成 `openspec/changes/result-sync-db/plan.md`。
- TEST 环境验收后，经负责人明确授权，再用同一提交发布生产。
- verification.md 中全部 AC 通过后归档该 change。
