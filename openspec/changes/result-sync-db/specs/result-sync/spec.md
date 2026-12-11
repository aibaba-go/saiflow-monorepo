# Spec Delta

## Purpose

把正式业务数据（已确认且按配置完成复核的模板结果）按平台管理员配置的同步规则准实时写入一个或多个同步库，供其他服务消费，同时不影响 SaiFlow 业务库与确认流程。

## ADDED Requirements

### Requirement: FR-ENTRY-010 默认同步库与同步账号
部署 SHALL 在同一 PostgreSQL 服务中创建独立于业务库的默认同步库 `saiflow_sync` 与专用写入账号：该账号只对同步库 `public` schema 中的表有增删改查权限，不能建表、改表、删表，不能连接业务库与其他同步库。该账号口令 SHALL 来自部署环境变量（服务器环境变量文件与 GitHub Secrets），由平台管理员在添加同步库时于界面填写。部署文档 SHALL 提供在同一服务中新增其他同步库及其写入账号的 SQL 模板，权限与默认同步库相同。

#### Scenario: AC-FR-ENTRY-010-01 同步账号不能访问业务库
- **GIVEN** 已部署的同步账号
- **WHEN** 用该账号连接业务库，或在同步库执行 `CREATE TABLE`
- **THEN** 两者均被数据库拒绝

### Requirement: FR-ENTRY-010 同步库管理
平台管理员 SHALL 能在 web-admin“数据同步 › 同步库”中添加、修改、停用、启用与删除多个同步库。每个同步库包含：名称（唯一）、说明、主机、端口、数据库名、schema（默认 `public`）、用户名、口令、SSL 模式（disable / require / verify-full）。页面 SHALL 提供“使用默认同步库”，预填默认同步库的主机、库名与用户名。口令 SHALL 加密保存，界面与接口 SHALL NOT 返回口令；修改时留空表示不变。保存前 SHALL 通过连接测试；测试、保存、停用、启用与删除 SHALL 写入操作日志。被规则引用的同步库 SHALL NOT 被删除（409）。停用同步库后，其规则的同步记录保持待处理，启用后处理。没有启用的同步库时，新建规则 SHALL 返回 409 并提示先添加同步库；确认与复核照常进行，同步照常登记。

#### Scenario: AC-FR-ENTRY-010-02 添加默认同步库
- **GIVEN** 已部署默认同步库与同步账号
- **WHEN** 平台管理员点击“使用默认同步库”，填写口令，点击测试，再保存
- **THEN** 测试显示连接成功、PostgreSQL 版本与每项检查通过；列表显示该同步库，再次打开时口令只显示“已设置”

#### Scenario: AC-FR-ENTRY-010-03 多个同步库
- **GIVEN** 同步库 A 与 B，同一模板的规则 R1 写入 A、规则 R2 写入 B
- **WHEN** 一份该模板的结果成为正式业务数据
- **THEN** A 与 B 的目标表各写入一份，产生两条同步记录

#### Scenario: AC-FR-ENTRY-010-10 停用与删除同步库
- **GIVEN** 规则 R 使用同步库 A
- **WHEN** 平台管理员停用 A，一份结果成为正式业务数据，再启用 A；另尝试删除 A
- **THEN** 停用期间同步记录保持待处理、目标表不变，启用后写入；删除返回 409 并列出引用 A 的规则

### Requirement: FR-ENTRY-010 引用中的同步库位置保护
被任一规则引用的同步库，其主机、端口、数据库名与 schema SHALL NOT 原地更改；请求 SHALL 返回 409 并列出引用规则，原配置保持不变。名称、说明、用户名、口令与 SSL 模式 SHALL 仍可维护并须通过连接测试。换目标位置 SHALL 新增同步库并复制规则，旧同步库与历史保持原绑定，以免撤销与手动删除清理错位置。

#### Scenario: AC-FR-ENTRY-010-11 引用中的同步库保持清理位置
- **GIVEN** 规则 R 引用同步库 A
- **WHEN** 平台管理员尝试更改 A 的主机、端口、数据库名或 schema，再维护名称或口令
- **THEN** 连接位置更改返回 409 并列出 R，原配置不变；名称与凭据维护通过连接测试后仍可保存；换库通过新增同步库并复制规则完成，不重定向旧历史的清理

### Requirement: FR-ENTRY-010 同步库连接安全检查
连接测试与保存 SHALL 拒绝以下配置：主机不是平台数据库主机，且不在部署允许的主机列表中；数据库名为业务库；与已有同步库的主机、端口、数据库与 schema 都相同；账号为超级用户或拥有 `CREATEROLE` / `CREATEDB`；账号对所配置的 schema 或数据库有 `CREATE` 权限，或对 schema 没有使用权限；同一账号能连接业务库。被拒绝时 SHALL 返回 422 并说明原因，原配置保持不变。

#### Scenario: AC-FR-ENTRY-010-04 拒绝指向业务库或高权限账号
- **GIVEN** 同步库编辑页面
- **WHEN** 平台管理员把数据库名填为业务库，或使用超级用户账号，或使用对 schema 有 CREATE 权限的账号进行测试
- **THEN** 每种情况都返回 422 并给出对应原因，已保存的配置不变

### Requirement: FR-ENTRY-010 同步运行参数
平台管理员 SHALL 能在“数据同步 › 运行设置”中配置：同步总开关（默认开）、轮询间隔（1–60 秒，默认 5）、最大重试次数（0–20，默认 8）、首次重试间隔（5–600 秒，默认 10，之后每次翻倍）、最大重试间隔（60–86400 秒，默认 7200）、单条同步超时（5–120 秒，默认 30）、单条语句超时（1–60 秒，默认 10，不大于单条同步超时）、补数最大天数（1–366，默认 31）、补数最大任务数（1–100000，默认 10000）。每项 SHALL 显示范围、默认值与说明。超出范围 SHALL 返回 422；修改 SHALL 在一个轮询间隔内生效，无需重启，并写入操作日志。

#### Scenario: AC-FR-ENTRY-010-05 关闭总开关
- **GIVEN** 总开关为开
- **WHEN** 平台管理员关闭总开关，随后一份结果成为正式业务数据，再打开总开关
- **THEN** 关闭期间同步记录保持待处理、目标表不变；打开后在一个轮询间隔内写入

#### Scenario: AC-FR-ENTRY-010-06 参数校验
- **GIVEN** 运行设置页面
- **WHEN** 平台管理员把单条语句超时设为 40 秒、单条同步超时设为 30 秒并保存
- **THEN** 返回 422，设置不变

### Requirement: FR-ENTRY-010 同步规则管理
只有平台管理员 SHALL 能新建、修改、暂停、恢复、停用、复制同步规则；没有平台管理员会话的请求（含普通用户会话）访问任何 `/admin/sync` 接口 SHALL 返回 401。规则包含：名称、说明、同步库（必填，创建后不可更改；需要换库时复制规则）、文档格式模板（必填）、限定租户（可选，空 = 该模板的所有租户）、一个或多个写入步骤、撤销方式与状态（启用 / 暂停 / 停用）。每次保存 SHALL 生成新的规则版本并写入操作日志；并发修改 SHALL 以版本冲突（409）拒绝后到者。

#### Scenario: AC-FR-ENTRY-010-07 平台管理员新建规则
- **GIVEN** 同步库中已建好表 `po_header` 与 `po_lines`，Purchase Order 模板已启用
- **WHEN** 平台管理员保存一条包含两个写入步骤（表头 → `po_header`，明细 → `po_lines`）的规则
- **THEN** 规则保存为版本 1、状态为启用，操作日志记录本次新建

#### Scenario: AC-FR-ENTRY-010-08 非平台管理员无权配置
- **GIVEN** 一位组织 owner 的用户会话（没有平台管理员会话）
- **WHEN** 调用同步库、同步规则、运行设置或同步记录的任一接口
- **THEN** 返回 401，配置不变

#### Scenario: AC-FR-ENTRY-010-09 修改生成新版本与并发冲突
- **GIVEN** 版本 1 的规则，两个平台管理员同时打开编辑
- **WHEN** 第一人保存，第二人随后基于版本 1 保存
- **THEN** 规则变为版本 2；第二人收到 409，需刷新后重做；之后的同步记录写入版本 2

### Requirement: FR-ENTRY-012 可用来源与参数名
字段映射来源与 SQL 参数 SHALL 使用同一套名称：表头字段 `分组.字段`；明细粒度下当前明细行的列 `row.列`；系统变量 `sys.job_id`、`sys.tenant_id`、`sys.tenant_name`、`sys.file_name`、`sys.template_code`、`sys.template_version`、`sys.confirmed_by`、`sys.confirmed_at`、`sys.official_at`、`sys.synced_at`、`sys.row_no`（从 1 开始，仅明细粒度）、`sys.row_count`。值取自任务当前确认的版本，缺失为空值。

#### Scenario: AC-FR-ENTRY-012-01 系统变量取值
- **GIVEN** 映射了 `sys.template_code`、`sys.template_version`、`sys.official_at` 的步骤
- **WHEN** 一份按 Purchase Order 模板版本 3 转换的结果于 2026-12-02 10:00:00 +07:00 复核通过
- **THEN** 目标行对应列为该模板编码、3 与该时间

### Requirement: FR-ENTRY-012 写入步骤与行粒度
每个写入步骤 SHALL 指定目标表（从同步库所配置 schema 的现有表中选择）与方式（字段映射 / SQL）。字段映射步骤 SHALL 指定行粒度：“每份单据一行”或“每个明细行一行”（须选一张明细表），明细粒度 SHALL 默认跳过所有已映射来源均为空的行，并可设置“仅当某列非空时写入”。SQL 步骤每份单据执行一次，明细由内置视图提供。一条规则的全部步骤 SHALL 在同步库的一个事务内按顺序执行，删除按相反顺序执行；任一步骤失败时整个事务回滚。

#### Scenario: AC-FR-ENTRY-012-02 表头与明细两步写入
- **GIVEN** 步骤 1 为表头 → `po_header`（每份单据一行），步骤 2 为明细 `items.goods` → `po_lines`（每个明细行一行）
- **WHEN** 含 3 行货品明细（其中 1 行全部为空）的任务成为正式业务数据
- **THEN** `po_header` 新增 1 行，`po_lines` 新增 2 行，行号为 1、2

#### Scenario: AC-FR-ENTRY-012-03 任一步骤失败整体回滚
- **GIVEN** 步骤 2 的第 2 行违反 `po_lines` 的约束
- **WHEN** 同步该任务
- **THEN** 同步失败，`po_header` 与 `po_lines` 均无该任务的新行

### Requirement: FR-ENTRY-012 字段映射方式
字段映射步骤 SHALL 为目标列逐个指定来源：单一来源（表头字段、明细列、系统变量）、常量，或拼接（多个来源与常量文字按顺序连接，可跳过空值）；未映射的列不写入。步骤 SHALL 指定一个映射为 `sys.job_id` 的关联列；明细粒度且写入方式为“更新”时 SHALL 另映射 `sys.row_no`。界面 SHALL 提供“按名称自动匹配”。保存时目标列不存在、列类型不支持、来源不在模板当前版本中或缺少关联列 SHALL 返回 422 并指出出错的列。

#### Scenario: AC-FR-ENTRY-012-04 单据一行映射
- **GIVEN** `header.po_no` → `po_no`、`sys.job_id` → `saiflow_job_id`，供应商名称由 `vendor.name` 与 `vendor.branch` 以 " / " 拼接 → `vendor`
- **WHEN** PO 号 "PO-0012"、供应商 "ACME" 分支 "HQ" 的任务成为正式业务数据
- **THEN** `po_header` 新增一行：`po_no` = "PO-0012"，`vendor` = "ACME / HQ"，`saiflow_job_id` 为任务 ID

#### Scenario: AC-FR-ENTRY-012-05 无效映射被拒绝
- **GIVEN** 模板当前版本没有字段 `header.foo`
- **WHEN** 平台管理员保存来源为 `header.foo` 的映射，或保存没有关联列的步骤
- **THEN** 返回 422 并指出出错的列，规则不变

#### Scenario: AC-FR-ENTRY-012-06 按名称自动匹配
- **GIVEN** 目标表列 `po_no`、`order_date` 与模板字段 `header.po_no`、`header.order_date`
- **WHEN** 平台管理员点击“按名称自动匹配”
- **THEN** 两列自动填入同名来源，其余列保持未映射，直到保存才生效

### Requirement: FR-ENTRY-012 字段映射写入方式
字段映射步骤 SHALL 支持两种写入方式。“替换”（默认）：按关联列删除该任务原有行后插入。“更新”：按关联列（明细粒度再加行号列）插入或只更新已映射的列，保留下游写入的其他列，并删除该任务多出的旧明细行；目标表须在这些列上有唯一约束，否则保存时返回 422。

#### Scenario: AC-FR-ENTRY-012-07 更新方式保留下游列
- **GIVEN** “更新”方式的表头步骤，目标表另有下游维护的列 `erp_status` = "DONE"
- **WHEN** 该任务被删除结果后重新确认，PO 号改为 "PO-0013"
- **THEN** 该行 `po_no` 变为 "PO-0013"，`erp_status` 仍为 "DONE"

### Requirement: FR-ENTRY-012 字段值转换
每个映射列 SHALL 可按顺序配置转换：去空格、转大写 / 小写、文本替换、截取前 N 个字符、加前缀 / 后缀、值对照表（未命中时为原值或指定值）、数值清理（去千分位与货币符号）、保留 N 位小数（四舍五入，十进制运算）、日期解析（日 / 月 / 年顺序可选，默认日月年；年份 ≥2400 按泰历换算为公历）。最后 SHALL 按目标列类型写入；空值时使用默认值或 NULL。每列 SHALL 可设转换失败时“同步失败”（默认）或“写入 NULL”。

#### Scenario: AC-FR-ENTRY-012-08 金额、泰历日期与值对照
- **GIVEN** 金额列 `numeric(14,2)`、日期列 `date`、状态列使用对照表 {"Paid": "P", "Unpaid": "U"}
- **WHEN** 结果中金额为 "฿1,234.505"、日期为 "15/03/2567"、状态为 "Paid"
- **THEN** 目标行金额为 1234.51，日期为 2024-03-15，状态为 "P"

#### Scenario: AC-FR-ENTRY-012-09 转换失败
- **GIVEN** 整数列 `qty` 设为“同步失败”，结果中 qty 为 "abc"
- **WHEN** 同步该任务
- **THEN** 同步失败，目标表不变，同步记录指出步骤、列 `qty` 与原值 "abc"；若该列设为“写入 NULL”，则写入成功且 `qty` 为 NULL

### Requirement: FR-ENTRY-012 SQL 方式
SQL 步骤 SHALL 包含写入 SQL（必填）与删除 SQL（必填，删除该任务在该步骤写入的数据），并 SHALL 可设“写入前先执行删除 SQL”（默认开；写入 SQL 按键更新时可关闭以保留下游列）。删除 SQL 用于写入前清除、撤销与删除同步记录。每条 SQL SHALL 是单条 INSERT / UPDATE / DELETE / MERGE（含 `INSERT … ON CONFLICT`）；多条语句、DDL、事务控制、`COPY`、写入内置视图、引用所配置 schema 与内置视图以外对象（`pg_catalog` 内置函数除外）的语句 SHALL 在保存时返回 422 并指出行列位置。删除 SQL SHALL 只使用 `sys.` 参数与 `src_document` 的 `sys__` 列。

#### Scenario: AC-FR-ENTRY-012-10 不允许的语句
- **GIVEN** 平台管理员编辑 SQL 步骤
- **WHEN** 保存 `DROP TABLE po_header`、`INSERT …; DELETE …` 或引用 `saiflow_v3.users` 的语句
- **THEN** 返回 422 并指出位置，规则不变

### Requirement: FR-ENTRY-012 SQL 内置视图
执行 SQL 步骤时，系统 SHALL 在同步库的本次事务中提供只含当前任务数据的内置视图：`src_document`（一行：每个表头字段一列，列名为 `分组__字段`；每个系统变量一列，列名为 `sys__变量`）与每张明细表一个 `src_分组__表`（每个明细行一行，含 `sys__job_id`、`sys__row_no` 与每个明细列；所有列为空的行不出现，行号按出现顺序从 1 开始）。内置视图 SHALL 在事务结束时消失，不在同步库中留下对象。撤销与删除记录时，`src_document` 只有 `sys__job_id`、`sys__tenant_id`、`sys__tenant_name`、`sys__file_name`、`sys__template_code`、`sys__template_version` 有值，明细视图为空。

#### Scenario: AC-FR-ENTRY-012-12 用明细视图写入
- **GIVEN** 写入 SQL 为 `INSERT INTO po_lines(saiflow_job_id, row_no, sku, qty) SELECT sys__job_id, sys__row_no, sku, qty FROM src_items__goods`，模板中 `qty` 为小数
- **WHEN** 含 3 行明细（其中 1 行全空）、某行 qty 为 "1,200" 的任务被同步
- **THEN** `po_lines` 新增 2 行，行号为 1、2，该行 `qty` 为 1200

### Requirement: FR-ENTRY-012 内置视图列类型
内置视图的列类型 SHALL 按模板字段类型：整数为 bigint，小数与金额为 numeric（去千分位与货币符号），日期为 date（日月年，年份 ≥2400 按泰历换算），其他为 text；缺失为 NULL。值无法转换时 SHALL 按步骤设置“同步失败”（默认，指出字段与原值）或为 NULL。

#### Scenario: AC-FR-ENTRY-012-13 用表头视图写入
- **GIVEN** 写入 SQL 为 `INSERT INTO po_header(saiflow_job_id, po_no, order_date) SELECT sys__job_id, upper(header__po_no), header__order_date FROM src_document`，模板中 `order_date` 为日期
- **WHEN** PO 号 "po-0012"、日期 "15/03/2567" 的任务被同步
- **THEN** `po_no` 为 "PO-0012"，`order_date` 为 2024-03-15，同步库中没有新增名为 `src_*` 的对象

### Requirement: FR-ENTRY-012 SQL 参数与类型
SQL 中 SHALL 也可使用参数 `:名称` 或 `:名称|类型`。名称为可用来源（明细值通过内置视图使用，`row.` 与 `sys.row_no` 不可用），类型为 text（默认）、int、number、date、timestamp、bool、json，转换规则与字段值转换一致（date 按日月年并换算泰历）。字符串、注释与 `::` 类型转换中的内容 SHALL NOT 被识别为参数。未知名称或类型 SHALL 返回 422。参数值与内置视图中的值 SHALL 一律以绑定参数传入，SHALL NOT 拼接进 SQL 文本。

#### Scenario: AC-FR-ENTRY-012-11 参数绑定与类型
- **GIVEN** 写入 SQL 为 `INSERT INTO po_header(po_no, order_date, job_id) VALUES (:header.po_no, :header.order_date|date, :sys.job_id) ON CONFLICT (job_id) DO UPDATE SET po_no = excluded.po_no`
- **WHEN** PO 号为 `x'); DROP TABLE po_header; --`、日期为 "15/03/2567" 的任务被同步
- **THEN** `po_no` 原样保存该文本，`order_date` 为 2024-03-15，表仍存在

### Requirement: FR-ENTRY-012 配置引导与样例
规则编辑器 SHALL 以向导引导配置：选择同步库与模板 → 选择预设 → 配置步骤 → 试运行 → 保存。编辑器 SHALL 提供：
- 预设“表头一行”“表头 + 明细”“只要明细”“空白”，按所选模板生成步骤，并按名称自动匹配列、填入关联列与行号列；
- 样例任务：选择一份该模板的正式业务数据任务后，每个来源与内置视图列显示样例值，每个映射列显示转换后的预览值或转换失败原因；
- SQL 方式的“生成示例 SQL”（按目标表与内置视图生成写入 SQL 与删除 SQL，同名列自动对应，未对应的列以注释列出）、内置视图面板（列、类型、样例值，点击插入）与常用写法片段（写入表头、写入明细、按键更新、删除）；
- “生成建表 SQL 建议”：按模板字段与类型生成表头表与明细表的 `CREATE TABLE` 语句供 DBA 使用，系统 SHALL NOT 执行；
- 每个配置项的说明与示例；校验错误 SHALL 说明原因与修复方法。

#### Scenario: AC-FR-ENTRY-012-14 表头加明细预设
- **GIVEN** Purchase Order 模板（表头字段含 `header.po_no`，明细表 `items.goods`），同步库中有 `po_header` 与 `po_lines`
- **WHEN** 平台管理员选择预设“表头 + 明细”，并为两步分别选择 `po_header` 与 `po_lines`
- **THEN** 生成两个步骤：步骤 1 每份单据一行，步骤 2 每个明细行一行且明细表为 `items.goods`；同名列已匹配，关联列与行号列已填入

#### Scenario: AC-FR-ENTRY-012-15 样例值与转换预览
- **GIVEN** 样例任务的金额为 "฿1,234.505"，该来源映射到 `numeric(14,2)` 列，转换为数值清理、保留 2 位
- **WHEN** 平台管理员查看该列
- **THEN** 显示原值 "฿1,234.505" 与预览 1234.51；把转换改为整数列时显示转换失败的原因

#### Scenario: AC-FR-ENTRY-012-16 生成示例 SQL
- **GIVEN** SQL 步骤的目标表为 `po_lines`，模板有明细表 `items.goods`
- **WHEN** 平台管理员点击“生成示例 SQL”
- **THEN** 写入 SQL 与删除 SQL 被填入，保存校验通过，用样例任务试运行成功

#### Scenario: AC-FR-ENTRY-012-17 建表建议不执行
- **GIVEN** Purchase Order 模板，同步库中还没有对应表
- **WHEN** 平台管理员点击“生成建表 SQL 建议”
- **THEN** 显示表头表与明细表的 `CREATE TABLE` 语句（含 `saiflow_job_id` 与唯一约束），可复制；同步库中没有新建任何表

#### Scenario: AC-FR-ENTRY-012-18 校验错误给出修复方法
- **GIVEN** 写入方式为“更新”的表头步骤，目标表 `po_header` 在关联列上没有唯一约束
- **WHEN** 平台管理员保存
- **THEN** 返回 422，提示说明原因，并给出需要 DBA 执行的 `ALTER TABLE po_header ADD UNIQUE (saiflow_job_id)`

### Requirement: FR-ENTRY-011 自动同步
任务成为正式业务数据时（确认且无需复核，或最终级复核通过），系统 SHALL 在同一事务中为每条匹配的启用或暂停规则登记一次同步；匹配条件为确认版本使用的文档格式模板相同，且限定租户为空或等于任务租户。正常情况下，启用规则 SHALL 在 10 秒内完成写入。暂停规则或停用同步库的同步 SHALL 保留，恢复后写入；停用规则不登记。通用结果 SHALL NOT 同步。

#### Scenario: AC-FR-ENTRY-011-01 确认后准实时写入
- **GIVEN** Purchase Order 模板有一条启用规则，组织复核层级为 0
- **WHEN** 成员确认一份 Purchase Order 结果
- **THEN** 10 秒内目标表出现对应的行，同步记录状态为成功

#### Scenario: AC-FR-ENTRY-011-02 复核通过才同步
- **GIVEN** 复核层级为 2 的组织
- **WHEN** 成员确认，一级复核通过，再二级复核通过
- **THEN** 二级复核通过之前目标表没有该任务的行；通过后写入

#### Scenario: AC-FR-ENTRY-011-03 暂停与停用
- **GIVEN** 同一模板一条暂停规则 A 和一条停用规则 B
- **WHEN** 一份结果成为正式业务数据，之后平台管理员恢复 A
- **THEN** A 在恢复后写入该任务，B 没有同步记录

#### Scenario: AC-FR-ENTRY-011-04 通用结果不同步
- **GIVEN** 一份通用结果
- **WHEN** 该任务成为正式业务数据
- **THEN** 不产生同步记录

### Requirement: FR-ENTRY-011 同步按当前状态重做
处理一条规则对一个任务的同步时，系统 SHALL 按处理时该任务的当前状态执行：任务是正式业务数据时，先删除该任务在各步骤已写入的数据（“替换”方式按关联列删除；SQL 步骤开启“写入前先执行删除 SQL”时执行删除 SQL；“更新”方式不删除），再写入确认版本；任务已不是正式业务数据时按撤销方式处理。同一任务同一规则 SHALL 按登记顺序处理，重复处理结果相同。

#### Scenario: AC-FR-ENTRY-011-05 重新确认不重复
- **GIVEN** 已同步 3 行明细（“替换”方式）的任务，被删除结果后重新识别，确认为 2 行
- **WHEN** 同步处理完成
- **THEN** 目标表中该任务只有新的 2 行

### Requirement: FR-ENTRY-011 删除结果时撤销
已同步任务的结果被删除时，系统 SHALL 为每条曾同步过该任务的规则登记撤销。规则的撤销方式 SHALL 为“删除已写入的数据”（默认：字段映射步骤按关联列删除，SQL 步骤执行删除 SQL）或“保留”。

#### Scenario: AC-FR-ENTRY-011-06 删除结果后撤销
- **GIVEN** 撤销方式为“删除已写入的数据”的两步规则，已同步任务 J
- **WHEN** 用户删除 J 的结果
- **THEN** 10 秒内 `po_lines` 与 `po_header` 中 J 的行被删除，同步记录为撤销成功

### Requirement: FR-ENTRY-011 失败重试不影响确认
写入同步库失败（连接失败、约束冲突、转换失败、超时）时，确认与复核 SHALL 照常成功。系统 SHALL 按运行设置的重试次数与间隔自动重试；用尽后记录 SHALL 标为“失败”并停止自动重试。一个同步库不可用 SHALL NOT 影响其他同步库的同步。web-admin 健康页与数据同步页 SHALL 显示当前失败记录数与各同步库的连接状态。

#### Scenario: AC-FR-ENTRY-011-07 同步库不可用
- **GIVEN** 同步库 A 停止服务，同步库 B 正常
- **WHEN** 成员确认一份同时匹配 A、B 规则的结果
- **THEN** 确认成功；B 的同步成功，A 的同步记录进入重试；A 恢复后，下一次重试写入成功

#### Scenario: AC-FR-ENTRY-011-08 重试用尽
- **GIVEN** 最大重试次数为 8，一条每次都违反约束的同步
- **WHEN** 首次处理与 8 次重试全部失败
- **THEN** 记录状态为失败，不再自动重试，失败数加 1

### Requirement: FR-ENTRY-011 同步记录查询
平台管理员 SHALL 能按同步库、规则、状态（待处理 / 成功 / 重试中 / 失败）、任务 ID、租户与时间查询同步记录。每条记录 SHALL 显示任务、租户、同步库、规则与规则版本、动作（写入 / 撤销 / 删除）、触发方式（确认 / 删除结果 / 重试 / 补数 / 删除记录）、尝试次数、各步骤写入或删除行数、耗时、最后错误（步骤、列、行号、数据库错误码与消息）与时间。错误信息 SHALL NOT 包含口令或连接串。

#### Scenario: AC-FR-ENTRY-011-09 查询失败记录
- **GIVEN** 规则 A 有 2 条失败记录和 5 条成功记录
- **WHEN** 平台管理员按规则 A、状态“失败”查询
- **THEN** 返回 2 条，各自显示最后错误与规则版本

### Requirement: FR-ENTRY-011 同步记录手动删除
同步记录 SHALL NOT 自动删除。平台管理员 SHALL 能删除选中的记录，或按条件（同步库、规则、状态、截止时间）批量删除。删除 SHALL 以“任务 + 规则”为单位：系统 SHALL 先删除该任务由该规则写入同步库的数据（字段映射步骤按关联列删除，SQL 步骤执行删除 SQL，与规则的撤销方式无关），成功后再删除该任务在该规则下的全部同步记录；同步库删除失败时 SHALL 保留这些记录，显示失败原因，并可重试删除。范围内有待处理或重试中的记录时 SHALL 返回 409 且不删除任何内容。确认对话框 SHALL 显示将删除的记录数、涉及的任务数与同步库，并提示：任务若仍是正式业务数据，可用补数重新写入。每次删除请求 SHALL 写入一条操作日志。SaiFlow 中的任务与结果 SHALL NOT 被删除。

#### Scenario: AC-FR-ENTRY-011-10 按条件删除
- **GIVEN** 11 月之前有 300 个任务的 300 条成功记录、2 条失败记录
- **WHEN** 平台管理员按“状态 = 成功，截止 2026-11-01”批量删除
- **THEN** 对话框提示删除 300 条记录、涉及 300 个任务；完成后这些记录被删除，同步库中这 300 个任务的数据被删除，失败记录保留，操作日志新增一条删除记录

#### Scenario: AC-FR-ENTRY-011-11 不能删除处理中的记录
- **GIVEN** 选中的记录中有 1 条为重试中
- **WHEN** 平台管理员删除选中的记录
- **THEN** 返回 409，所有选中的记录与同步库数据都保留

#### Scenario: AC-FR-ENTRY-011-12 同步库删除失败时保留记录
- **GIVEN** 已同步任务 J，同步库停止服务
- **WHEN** 平台管理员删除 J 的同步记录
- **THEN** 删除显示失败与原因，J 的记录仍在；同步库恢复后重试删除，同步库中 J 的行与 J 的记录都被删除

#### Scenario: AC-FR-ENTRY-011-17 删除记录后不影响业务数据
- **GIVEN** 任务 J 的同步记录与同步库数据已被删除
- **WHEN** 用户查看 J，随后对 J 成为正式业务数据的日期补数
- **THEN** J 的结果仍为正式业务数据；补数后同步库中重新出现 J 的行

### Requirement: FR-ENTRY-011 试运行
平台管理员 SHALL 能用一份已是正式业务数据的任务试运行规则（含未保存的修改）：系统 SHALL 按步骤展示将写入的行或 SQL 与参数值、内置视图内容（每步最多 50 行），在同步库实际执行后回滚，并返回各步骤的执行结果或数据库错误。试运行 SHALL NOT 改变目标表，SHALL NOT 产生同步记录。

#### Scenario: AC-FR-ENTRY-011-13 试运行后回滚
- **GIVEN** 一条两步规则与一份含 2 行明细的正式业务数据任务
- **WHEN** 平台管理员试运行
- **THEN** 页面显示步骤 1 写入 1 行、步骤 2 写入 2 行且执行成功；目标表行数不变，没有新的同步记录

#### Scenario: AC-FR-ENTRY-011-14 试运行显示错误
- **GIVEN** 映射使目标表 NOT NULL 列为空
- **WHEN** 平台管理员试运行
- **THEN** 页面显示出错的步骤与数据库返回的约束错误，目标表不变

### Requirement: FR-ENTRY-011 手动重试与补数
平台管理员 SHALL 能对失败记录单条或批量重试，也 SHALL 能按规则与成为正式业务数据的日期范围补数：系统为范围内当前仍是正式业务数据、且匹配规则的任务登记同步。范围超过运行设置中的补数最大天数或最大任务数时 SHALL 返回 422。自动同步 SHALL 优先于补数处理。重试与补数 SHALL 写入操作日志。

#### Scenario: AC-FR-ENTRY-011-15 重试失败记录
- **GIVEN** 一条失败记录，原因已被修复
- **WHEN** 平台管理员点击重试
- **THEN** 该记录重新处理并成功，操作日志记录本次重试

#### Scenario: AC-FR-ENTRY-011-16 按日期补数
- **GIVEN** 补数最大天数为 31，11 月 1–10 日有 40 份匹配的正式业务数据
- **WHEN** 平台管理员对该规则补数 11 月 1–10 日，再尝试补数 11 月 1 日–12 月 15 日
- **THEN** 前者登记 40 条同步并全部写入；后者返回 422
