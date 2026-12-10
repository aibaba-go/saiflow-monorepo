# 下游处理确认、重试与管理监控 Implementation Plan

> **For agentic workers:** 使用 `executing-plans` 在主会话逐任务执行，并在实现前加载 `test-driven-development`。负责人已确认 R1..R6 与 Task 0..8 的实施范围；没有提交、推送或发布授权。原步骤保留为计划定义，实际进度和命令偏差见本 change 的 [verification.md](verification.md)。

**Goal:** 为每个接入应用建立逐租户、规则、单据版本的下游成功确认、失败重试、删除屏蔽和独立 PC admin 管理监控闭环。

**Architecture:** 同步库继续只读，业务配置库保存最小处理状态、已签发尝试和追加式变更记录。查询在同一个目标库 REPEATABLE READ 事务内读取完整单据、计算版本，结合共享系统状态过滤后分页；只对实际响应页签发可回报尝试。沿用现有认证、配额、双副本、后台会话及生成式 OpenAPI，不增加调度器或业务数据副本。

**Tech Stack:** FastAPI、Pydantic、SQLAlchemy async、PostgreSQL、psycopg、Alembic、React、Ant Design、TanStack Query、Vitest、pytest、pnpm、Docker Compose、Caddy。

**Spec:** [提案](proposal.md)、[result-sync delta](specs/result-sync/spec.md)、[web-admin delta](specs/web-admin/spec.md)。FR-ENTRY-016/019/020 与 FR-ENTRY-030..041，原 49 个 AC 加批准的 12 个边界 AC，共 61 个；前置查询契约见 [sync-query-api](../sync-query-api/specs/result-sync/spec.md)。

## Global Constraints

- 仅操作下游处理记录与重试状态，不修改、删除原任务、OCR 结果、正式业务数据、同步库目标行或同步写入记录。
- 首次普通失败不计重试；默认最多再重试 3 次，第 3 次仍失败进入人工核对。查询不扣次数，重复报告同一次结果不重复计数。
- 接入应用、租户、规则、单据身份、版本隔离；新版本不继承旧版本的成功、失败、次数或删除屏蔽。
- 保留 POST `/api/integration/v1/query`、必填字符串 `ruleCode`/`tenantId`、Header `appid`/`appSecret`、Asia/Bangkok `from` 与整数毫秒 `timestemp`。
- 默认每页 100、最多 500 份单据；完整主子记录，金额和大整数不损失精度，不展开隐藏身份列。
- 删除停止下发该应用的该版本，不提供恢复删除、清零、追加额度、ERP 执行、领取租约、未回报超时失败或自动重试。
- 两个查询副本共享权限与处理状态；取消发布/删除中 404、停用/无效凭据 401、收权 403；处理元数据不是认证令牌。
- 管理操作仅独立平台管理员；沿用 CSRF、STD-005/006/008、中文/英文和等待/冲突反馈。
- 不记录凭据、完整 Header、连接串或业务 JSON；只保存必要身份密文、摘要、状态和受控分类。
- 在当前 `develop` 工作，保留无关修改；Python 命令仅在 `services/api/` 执行，临时产物只在仓库根 `temp/`。
- 不手改生成客户端、已合并迁移或前置 change；不创建 `design.md`、`tasks.md`。验证和部署证据仅进入本 change 的 `verification.md`。
- 每项代码修改映射 FR/NFR；本次只新增本方案。后续实现、选择性提交、推送/TEST 部署分别受授权控制，既往授权不延续。

## Review Focus

1. 明细单独修改、仅 LINE、无同步时间，以及相同内容重建的版本定义：任务 2 覆盖，不能以请求时间或不变主键生成版本。
2. 两副本重复拉取/回报、成功与失败竞争、迟到旧结果：任务 4/5 覆盖，一次尝试最多接受一个结果，不覆盖成功或删除。
3. 大量已确认前缀、深分页、巨量明细和状态并发变化：任务 4 覆盖，正确有效分页或明确失败，不能伪造空页、hasMore 或截断成功。
4. 隐藏身份、跨授权引用、备注夹带凭据和查询角色权限重置：任务 1/2/5/6/7 覆盖，不泄露数据，不扩大业务库写权限。
5. 上限修改、未观察的新数据、已消失旧版本和监控依赖故障：任务 3/6/7 覆盖，适用上限清晰，不把历史记录或 HTTP 200 解释为当前可重试存量。

---

## 1. 已核实的接入点

以下是 2026-12-10 的代码事实，不代表新功能已实现。

| 现有代码 | 事实及本方案接入方式 |
|---|---|
| `services/api/app/query_main.py:83-146` | 认证、解析、共享配额、目标读取、安全日志已有；增加重试和结果路由并复用这一请求边界。 |
| `services/api/app/integration/executor.py:76-206` | 目标库只读 REPEATABLE READ，当前先 LIMIT/OFFSET；拆出候选流和完整单据读取，避免先分页后过滤。 |
| `services/api/app/integration/query_config.py:21-44` | DOCUMENT 唯一身份与 LINE_GROUP 单分组身份已有；沿用验证关系，不执行同步 SQL 推测读取。 |
| `services/api/app/integration/auth.py:20-90` | 每次直接认证并检查成对授权/发布状态，无权限缓存；新请求复用，不让引用绕过认证。 |
| `services/api/app/integration/quota.py:31-116` | 跨副本频率和并发占用已有；普通、重试及报告合计使用应用原配额。 |
| `services/api/app/integration/runtime.py:18-30` | 当前超时默认 10 秒、子行默认 1000、响应默认 5,000,000 字节、日志默认 30 天；不把日志保留套到屏蔽状态。 |
| `services/api/app/services/integration_app_service.py:137-177` | 应用修订、锁、配置保存及审计已有；追加应用级上限，不重置密钥/授权/频率。 |
| `services/api/app/services/audit_service.py:20-62` | 全局审计只保存操作者/动作/对象/结果，不含逐字段变更；新增独立追加式处理变更表，不扩写全局审计格式。 |
| `scripts/deploy/db-roles.sql:107-129` | 每次部署先撤销查询角色权限再逐表授予；新表权限必须同时更新迁移与这份清单，否则下次部署会丢失。 |
| `services/api/alembic/versions/0031_payment_cancellation.py:5-6` | 当前迁移链末尾为 0031，而非查询功能的 0029；计划新增 0032，实现前重查防止并行占号。 |
| `services/api/tests/integration/test_integration_query_api.py:30-83` | 已有两个真实查询应用实例、受限查询角色和本地目标库 fixture；扩展它验证持久化和并发，不只 mock 业务逻辑。 |
| `apps/web-admin/src/App.tsx:99-106`、`src/layout/AdminLayout.tsx:28-33` | 独立 admin 的同步管理导航已有；新增两个入口，不给 web-pc/LINE 增加权限。 |
| `packages/api-client/scripts/generate.sh:8-11` | 同时生成业务及集成 OpenAPI，typed client 由业务 OpenAPI 生成；沿用脚本。 |

## 2. 已确认的具体取舍

负责人于 2026-12-10 确认以下 R1..R6，授权在 develop 主会话按 TDD 实施 Task 0..8；不提交、推送、部署或归档。Task 0 将可观察行为补入本 change 的 delta spec 并严格校验，再执行任务 1..8。下文“建议”描述已批准的方案选择，不再表示待定。

### R1：逐条报告，业务数组保持原样

建议新增：

| 接口 | operationId | 输入与用途 |
|---|---|---|
| POST `/api/integration/v1/query` | `integrationQuery` | 保留原请求，返回普通有效集合。 |
| POST `/api/integration/v1/retry-query` | `integrationRetryQuery` | 与普通查询完全相同的请求字段/时间/分页，返回有效待重试集合。 |
| POST `/api/integration/v1/confirm` | `integrationConfirm` | 单条成功，不接受业务 JSON。 |
| POST `/api/integration/v1/fail` | `integrationFail` | 单条失败，只接受受控错误分类。 |

查询保持原顶层六字段，追加 `processing` 数组；与 `items` 按同一顺序、等长返回，不在业务对象塞入保留名：

```json
{
  "requestId": "req_example",
  "ruleCode": "R_8F3K2",
  "page": 1,
  "pageSize": 100,
  "hasMore": false,
  "items": [{ "po_number": "PO-1024", "lines": [] }],
  "processing": [{
    "recordId": "11111111-1111-4111-8111-111111111111",
    "documentId": "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb",
    "version": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    "attemptId": "22222222-2222-4222-8222-222222222222",
    "attemptNumber": 0,
    "retryCount": 0,
    "retryLimit": 3
  }]
}
```

客户端取得一对 item/processing 后只回报 recordId、version、attemptId，不回报页内下标或原始身份。

```json
{
  "ruleCode": "R_8F3K2",
  "tenantId": "1024",
  "recordId": "11111111-1111-4111-8111-111111111111",
  "version": "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
  "attemptId": "22222222-2222-4222-8222-222222222222"
}
```

`fail` 允许另加 `errorCode: "CLIENT_PROCESSING_FAILED"`，默认同值。成功/失败响应：`requestId, recordId, version, status, retryCount, retryLimit, duplicate`；不返回新尝试，让客户端重新拉取获得下一尝试。GET 不提供这些能力。

错误：非法正文 400；无法匹配本应用授权范围内已签发引用统一 403，不区分猜中哪个部分；同尝试相反结果、终态或页签发竞争 409；资源规模 413、配额 429、依赖 503、超时 504，沿用 requestId/no-store。不新增批量报告及部分成功语义。逐条报告消耗原应用共享配额，默认60次/分钟时100份单据不能立即全部回报；调用文档需说明按Retry-After节流，管理员可沿用原频率配置，不自动扩大额度。

### R2：内容版本，而不是查询时间/MVCC 物理位置

- `documentId` 为身份域与类型化主身份元组的 HMAC-SHA256；主身份来自已验证 DOCUMENT identity_columns 或 LINE_GROUP 分组列。身份域含目标库 id、schema、主表、身份列及模式，处理隔离另含应用/租户/规则。
- 复用服务端 DATA_SOURCE_KEY，经固定用途标签派生 HMAC 子密钥；不使用可轮换 appSecret，不增加前端密钥或新的部署口令。
- 版本为独立用途 HMAC-SHA256 的规范化完整配置数据摘要：身份域、读取关系及参与列集合、主行已配置列（包含 hidden）、配置同步时间，以及每张已配置子表全部关联行。只读取配置所需列，不 SELECT *；不纳入未配置表/列或来源 OCR 载荷。版本摘要同样使用服务端子密钥，避免对低熵隐藏值做离线猜测。
- 内部规范化使用显式类型标签，日期/时间统一规则、Decimal 精确保留、JSON 对象键排序，子行按规范化行摘要稳定排序并保留重复次数；不能使用显示名称、SQL 返回顺序或二进制浮点转换制造变化。
- hidden/输出别名/子嵌套显示名调整不产生版本；读取关系、参与物理列、主身份配置变更产生新的读取身份/版本。取消发布/再次发布本身不改变版本。
- 表头或明细真实数据变化都产生新版本；仅 LINE 计算整个单据组摘要，不制造表头；没有时间列也能识别配置数据变化。
- **边界建议**：完全相同的配置数据重新写入，且没有变化的同步时间，仍是同版本。删除后重建若身份、内容和时间都完全相同，也沿用同版本；无时间列的内容 A→B→A 再次得到 A 的版本摘要，沿用其状态。未观察到的删除不凭空生成新一代。若要求这些情况下仍重新处理，需要独立可靠写入代号，超出本方案只读目标与不扩展同步链路的取舍，不能靠 xmin/ctid/请求时间冒充业务版本。
- 系统只保存摘要及可验证当前目标所需的最小身份密文（AAD 绑定记录 id/应用/租户/保留的 rule_code/document_id/version，规则删除置空不破坏历史密文）；不保存完整主子业务数据。密文不在接口、日志和审计中返回。

### R3：同版本共用未回报尝试，已接受结果不可改写

- 普通尝试编号 0；首次失败后重试编号依次为 1..适用上限。每个 record/编号只签发一个随机 UUID attemptId，两个副本并发拉取得到同一未回报尝试。
- 查询/重复读取不增加 retryCount；没有结果时同一尝试一直可读取，没有领取租约、超时失败或自动扣次。
- 同次重复相同结果返回 200、duplicate=true、当前状态；同次相反结果返回 409。首先持久化的结果胜出，不宣称下游业务执行 exactly-once。
- 重试成功或失败都使已完成 retryCount 增 1；初次成功/失败不增。只有失败且到上限才进入 EXHAUSTED，成功优先结束本次有效尝试。
- 旧失败的幂等重放不改变后来成功；DELETED 屏蔽优先，删除后的任何新报告 409，次数不变。旧版本结果只能更新旧记录，不能写当前版本。

| 当前状态 | 动作 | 新状态/计数 |
|---|---|---|
| PENDING | 初次成功 | SUCCEEDED / 0 |
| PENDING | 初次失败 | RETRY_PENDING / 0（零额度则 EXHAUSTED） |
| RETRY_PENDING | 当前重试失败且未到上限 | RETRY_PENDING / +1 |
| RETRY_PENDING | 当前重试失败且到上限 | EXHAUSTED / +1 |
| RETRY_PENDING | 当前重试成功 | SUCCEEDED / +1 |
| PENDING/RETRY_PENDING/EXHAUSTED | 管理员标成功 | SUCCEEDED / 不新增客户端重试次数 |
| 任意非 DELETED | 管理员删除 | DELETED / 次数不变 |
| SUCCEEDED/DELETED/EXHAUSTED | 重放旧失败或普通编辑 | 不激活、不清零、不增加额度 |

状态编辑保存已有 RETRY_PENDING 与备注不是失败尝试。管理“报告失败”是独立动作：消费已有未回报尝试；若 RETRY_PENDING 尚未签发下一尝试，管理员在同一事务签发并报告一次，受剩余额度及 record revision 控制。耗尽不能再报告新失败或恢复待重试；可外部人工核对后标成功。标成功/删除使未回报尝试失去修改状态的资格，但保留已接受结果用于幂等。

### R4：上限范围及既有记录采用快照

建议应用 `retry_limit` 为严格整数 0..100，默认 3；0 表示首次失败立即进入人工核对，不提供自动重试。负数、小数、bool、字符串及大于 100 返回字段级 422。

首次实际下发该版本时快照应用上限到记录 `retry_limit`。修改应用仅影响以后首次下发的新记录；已下发版本（包括未失败、待重试和耗尽）继续显示原适用上限，不因调高恢复耗尽，不因调低吞掉旧额度。管理界面明确“新记录生效”，两个副本读取同一配置，不增设第二套全局上限。

### R5：安全备注采用受控分类，不接受任意载荷

建议记录备注为可编辑 `note_code`，允许 `NONE / MANUAL_CHECK_REQUIRED / MANUAL_CHECK_COMPLETED`；失败分类只允许 `CLIENT_PROCESSING_FAILED / EXTERNAL_DEPENDENCY_FAILED / INVALID_CLIENT_RESULT`。页面显示对应中文/英文说明。

不接受自由文本错误堆栈、业务 JSON、Header 或连接串，避免承诺无法可靠实现的“任意文本自动清洗所有未知密钥”。未知字段/分类安全拒绝且不回显输入值；审核变更只记分类/状态/次数，当前凭据展示例外仍只在应用页。本选择满足安全备注维护，但自由文本备注不在建议实施范围。

### R6：真实统计与保留

- 已观测处理记录 = 成功构造响应并持久化签发的实际页记录；不为候选扫描、hasMore 探测或 HTTP 错误批量建“待处理”记录。网络中途丢失响应不推断客户端收到或处理成功。
- 默认展示全部已观测记录的当前状态分布；可选 first_issued_at 时间窗口（含 from、不含 to，ISO 带时区，最多 31 天）。这是版本记录分布，不是下游动作吞吐量；不重复累计同 record 的历史事件。
- 已观测 RETRY_PENDING 数量与“当前可读取待重试数量”分开。后者需按 scope 分批解密最小身份并只读验证目标当前版本，最多核验 5000 份、同时最多 2 个目标连接，整次不超过现有查询超时。
- 全部核验成功才返回 `current_retry_count` 及 `checked_at`。规模超限或依赖失败时该数值为 null，返回 `verification: "unavailable"`；不把部分计数、旧缓存或历史待重试当作当前值。已观测状态统计仍可显示，页面明确无法核验。
- 历史记录详情独立显示 `current_version: true/false/null`、checked_at；目标行消失/版本不同为 false，依赖不可用为 null；不覆写其历史状态，不创建业务副本。
- 普通调用日志继续使用现有 30 天默认策略。新实现不自动清理幂等、成功/删除屏蔽及其必要变更记录，不假定它们适用日志 TTL 或永久保留；数据生命周期清理需后续明确 PDPA 策略及防重新下发措施。现在不新增清理任务或任意“保留 N 天”承诺。

## 3. 数据模型、事务与资源方案

### 3.1 新表和应用字段

在 `services/api/app/models/integration.py` 登记三个模型，在 `app/models/__init__.py` 导出。

| 模型/表 | 字段及约束 |
|---|---|
| IntegrationConsumption / integration_consumptions | UUID id；app_id、tenant_id、rule_id（删除规则后允许置空但保留 rule_code）、rule_code；document_id、version（64 字符十六进制摘要）；最小 identity_cipher；status；retry_count、retry_limit 快照；revision；error_code、note_code；first_issued_at、last_issued_at、last_reported_at、updated_at。UNIQUE(app_id,tenant_id,rule_code,document_id,version)；CHECK 次数 0..retry_limit、状态及分类；不保存 business JSON。 |
| IntegrationConsumptionAttempt / integration_consumption_attempts | UUID id、record_id、number、issued_at、outcome（未回报 null，SUCCESS/FAILURE）、reported_at、error_code；UNIQUE(record_id,number)，编号 0..100；已接受结果不能被普通更新改写。 |
| IntegrationConsumptionChange / integration_consumption_changes | bigint id、record_id、发生时间、actor_type/actor_id、action、before_status/after_status、before_retry_count/after_retry_count、before_note_code/after_note_code、record_revision、attempt_id、安全分类、prev_hash/hash。按记录追加哈希链，复用现有审计的 SHA-256/创世摘要方式，record 锁内连接前项；签发/状态变更/管理修改有事件，不记原业务值。详情验证分页链及相邻边界，明确检查范围，不把单页检查当作全历史完整性证明。 |

应用追加 retry_limit 非空默认 3。处理表索引：scope + status + updated_at/id、scope + document_id/version；尝试按 record/number 唯一；变更按 record/时间/id。保存记录时不使用级联删除让业务行/调用日志清理移除屏蔽；应用/租户仍被引用时不新增删除能力。规则删除只保留必要 rule_code，不能让编号重新复用。

查询角色新增处理表 SELECT/INSERT/UPDATE、尝试 SELECT/INSERT/UPDATE、变更 SELECT/INSERT 及必要序列 USAGE；不给这三表 DELETE/TRUNCATE、不给变更 UPDATE。app 角色同样保留变更追加式权限，且角色重授予后显式撤销处理记录/尝试的 DELETE/TRUNCATE；追加权限保护通过明确 REVOKE UPDATE/DELETE/TRUNCATE 实施，与原 audit_log 一致；尝试表的触发器拒绝已报告 outcome/编号/身份改写。不要添加阻止超级用户测试夹具 TRUNCATE 的全角色触发器；运维权限不授予运行角色。迁移仅授予具体新增对象，不扩大 tenants/OCR/sync_rules/integration_apps 的写权限；全局 audit_log 的原权限不变。

### 3.2 事务顺序

1. 每请求认证、解析、共享频率/并发、授权/发布检查；配额有独立短事务，不能被后续状态 rollback 撤销。
2. 普通/重试读取目标时只读 REPEATABLE READ；系统处理状态另开 REPEATABLE READ 只读视图，按候选批次读取对应 scope/摘要，不读取全库已确认 id。
3. 在稳定目标候选顺序中检查有效状态，跳过有效 OFFSET，收集 pageSize+1 份有效单据。普通允许无记录或 PENDING；重试仅相同当前版本 RETRY_PENDING 且有额度。
4. 结束系统只读视图；保持目标视图至完整业务页和版本构造完毕。只保存 pageSize 个返回对象与一个轻量 lookahead，不保存整次扫描数据。
5. 在系统短写事务按 document_id/version 排序锁定实际页记录，以 UNIQUE + INSERT ON CONFLICT 防双副本重复；复查仍可下发，创建/复用未回报尝试，快照上限。若读取后发生确认/删除/重试迁移使页不再有效，整次 409，客户端从第一页重试；不静默少返回或返回旧尝试。首次签发/接受新结果/管理修改递增revision并追加变更；复用未回报尝试只更新last_issued_at，不追加签发事件或递增状态revision。
6. 将 processing 和业务页共同序列化，校验包含全部元数据的最终响应字节；失败时 rollback，成功 commit 后才返回 HTTP 200。不存在数据库提交与网络交付的分布式原子保证。
7. 报告用 SELECT FOR UPDATE 锁 record，再锁 attempt；验证 scope/version/已签发编号，原子保存结果、次数、状态、变更。重复结果不追加状态事件；持久化失败不能返回成功。
8. 管理修改/删除以 revision 做乐观并发检查，同样锁 record；全局管理员审计与处理变更在同事务。锁等待有界，按原资源错误安全失败。

两数据库不声称共享原子快照；单个响应的业务主子数据及其版本一定来自同一目标读视图，处理状态使用请求内视图及最终签发校验。请求已开始后并发收权/确认可影响进行中请求；这些动作完成之后新开始的请求不使用旧缓存。

### 3.3 有界有效分页

建议内部候选批量 100、单次最多扫描 5000 份主单据，另保留现有时间/连接/子行/响应限制。超过候选预算仍未找到有效页及确定 hasMore 时返回 413 `integration_scan_limit`，详情只说明缩小时间范围/页码，不给假空页或客户端游标。

在一个命名主游标顺序扫描，子记录分块读取/散列。候选只保留 typed identity/摘要与目标定位信息；每批状态匹配最多 100 个键。跳过的有效 OFFSET 不累积业务数据；最后在相同目标事务读取选中身份的完整主子数据。有效排序与现查询相同（同步时间、稳定身份，明确 NULL 顺序），不对联表行分页。

不向目标库写临时表，不使用 FDW/跨库 JOIN，不引入 Redis/CDC，不把所有成功标识拼成巨型 NOT IN。该方案以高过滤比例下可能明确限额失败换取有界资源；不承诺未经测试的吞吐量。索引建议仍由配置验证展示，不替目标库执行 DDL。

## 4. 管理协议和页面

建议管理路由均在原 `/api/v1/admin/integration` 下，依赖 get_admin/CSRF，不返回 app_secret：

| 路由 | operationId | 输入/响应 |
|---|---|---|
| GET `/consumptions` | adminIntegrationListConsumptions | app_id/tenant_id/rule_code/document_id/version/status/first_issued_from/first_issued_to/page/page_size；page 默认1，page_size 默认50、最大100；items,total，安全记录字段。 |
| GET `/consumptions/{id}` | adminIntegrationGetConsumption | 记录、分页变更记录（change_page 默认1、每页50）及当前版本核验结果；不返回 identity_cipher。 |
| PUT `/consumptions/{id}` | adminIntegrationUpdateConsumption | revision、note_code、可选 status=PENDING/RETRY_PENDING/SUCCEEDED；PENDING/RETRY_PENDING仅能保留当前同状态，SUCCEEDED可从任意非DELETED状态转入；其他反向转移409，无自动计次。 |
| POST `/consumptions/{id}/fail` | adminIntegrationFailConsumption | revision、受控 error_code；独立有效失败报告，不与备注保存混用。 |
| POST `/consumptions/{id}/delete` | adminIntegrationDeleteConsumption | revision；软屏蔽。已 DELETED 的重复删除幂等，其他旧 revision 冲突409。 |
| GET `/consumption-monitor` | adminIntegrationConsumptionMonitor | app_id/tenant_id/rule_code/from/to；observed_total、by_status、observed_retry_count、exhausted_count、current_retry_count、verification、checked_at。 |

新增 `/sync/consumptions` 和 `/sync/consumption-monitor`，都在 RequireAdmin 下。记录页用抽屉查看版本/次数/适用上限/安全分类/历史及实时核验，编辑合法状态和分类备注；成功、失败、删除分别确认，取消不发请求。DELETED 不显示恢复；EXHAUSTED 只允许备注、人工核对后成功和删除。

监控图和卡片只使用 API 真值；所有筛选通过 URL 保留 appId/tenantId/ruleCode/documentId/version/status，点击耗尽跳转精确记录列表，应用链接 `/sync/apps?appId=...`。原 QueryMonitorPage 的 HTTP 成功率与 SyncEvent 写入积压保持原口径，只增加处理监控链接/说明，不替换原指标。

应用编辑新增 retry_limit 与“首次不计、新记录生效”的说明，重用原 app revision/保存。调用示例及接口详情增加 retry-query/confirm/fail 文本，使用占位 record/attempt/version，不自动执行请求或持久化凭据。不是新建另一套静态协议文档：路由/JSON Schema 以生成 OpenAPI 为正本。

## 5. 实施任务（评审通过后执行）

### Task 0: 冻结方案选择与规格

**Files:** 本 change 的 `proposal.md`、`specs/result-sync/spec.md`、`specs/web-admin/spec.md`、`plan.md`。

**Interfaces:** Consumes: 已确认核心规则及 R1..R6 评审结论。Produces: 与本方案一致的可观察协议、版本、上限生效和监控契约。

- [ ] 将批准的 R1..R6 补入本 change，不改前置 change 或主规格；保留全部原 AC，再追加必要边界 AC。
- [ ] 运行 `openspec validate integration-consumption-lifecycle --strict`，Expected: valid；前置 result-sync 尚不存在的归档提示仍单列，不自动归档。
- [ ] 重查 `git status`、迁移链、现有测试基线和并行改动。只在本方案获批准后进入下列 TDD，不把本任务当作当前已完成。

### Task 1: 状态持久化、幂等仓储与最小权限

**Files:** Modify `services/api/app/models/integration.py`、`services/api/app/models/__init__.py`、`scripts/deploy/db-roles.sql`、`scripts/tests/db-roles.test.sh`、`scripts/tests/query-deploy.test.py`、`services/api/tests/integration/test_integration_schema.py`；Create `services/api/alembic/versions/0032_integration_consumption.py`、`services/api/app/repositories/integration_consumption_repo.py`、`services/api/app/integration/consumption_types.py`；Test Create `services/api/tests/integration/test_integration_consumption_schema.py`、`test_integration_consumption_repository.py`。

**Interfaces:** Consumes: AsyncSession、当前 Base/SCHEMA、IntegrationApp。Produces: 三个模型及应用retry_limit、QueryLog.operation（query/retry_query/confirm/fail，原记录默认query）；frozen `ConsumptionScope(app_id: int, tenant_id: int, rule_id: int, rule_code: str)`，在 consumption_types.py 定义；`async get_record(db: AsyncSession, record_id: UUID, *, lock: bool = False) -> IntegrationConsumption | None`、`async find_versions(db: AsyncSession, scope: ConsumptionScope, keys: list[tuple[str, str]]) -> dict[tuple[str, str], IntegrationConsumption]`、`async insert_record(db: AsyncSession, record_id: UUID, scope: ConsumptionScope, document_id: str, version: str, identity_cipher: str, retry_limit: int) -> IntegrationConsumption`。仓储不 commit；UNIQUE冲突返回原记录不覆写状态或快照。同一types文件定义frozen `ConsumptionSnapshot(status: str, retry_count: int, note_code: str)`；仓储提供 `async append_change(db: AsyncSession, record: IntegrationConsumption, actor_type: Literal["application", "admin", "system"], actor_id: str | None, action: str, before: ConsumptionSnapshot | None, attempt_id: UUID | None) -> IntegrationConsumptionChange`、`change_digest(change: IntegrationConsumptionChange) -> str`，action只接受ISSUED/RESULT_SUCCESS/RESULT_FAILURE/ADMIN_UPDATE/ADMIN_FAIL/DELETED，锁record后连接prev_hash。Task2仅向共享类型文件追加查询/候选类型。

- [ ] RED：写真实 PostgreSQL 测试，`test_record_scope_version_unique` 断言两副本同时 insert 同 scope/version 得同 id，A/B 或不同规则不合并；`test_role_permissions_survive_rebootstrap` 断言重新运行角色脚本后查询角色能状态写入、不能 DELETE 状态/变更、不能 UPDATE 业务表。
- [ ] RED：`test_attempt_outcome_and_changes_append_only` 断言尝试已接受 outcome 改写、变更 UPDATE/DELETE/TRUNCATE 被拒绝；`test_change_hash_chain_detects_tampering` 断言两项prev_hash相连且非法字段修改检查失败；`test_new_migration_chain_and_safe_roundtrip` 断言0031→新版本单一链、仅空新表允许降级，不删除有屏蔽记录的数据来方便回滚。将既有 test_integration_schema.py 中直接0029降级测试改成先在空新表下撤销新依赖、再0029 roundtrip、最后恢复新迁移，避免新外键导致旧测试失效。

```python
async def test_record_scope_version_unique(record_factory):
    first, repeated, other_app = await record_factory.concurrent_same_and_other_app()
    assert first.id == repeated.id
    assert first.id != other_app.id
    assert (first.retry_count, first.retry_limit) == (0, 3)
```

`record_factory` 是本任务测试内创建记录并运行真实仓储的 fixture；不把测试 helper 放进生产代码。
- [ ] Run: `uv run pytest tests/integration/test_integration_consumption_schema.py tests/integration/test_integration_consumption_repository.py -v`（services/api）。Expected RED: 新表/约束或权限断言失败；建立最小接口后不接受 fixture 拼写/环境错误作为 RED。
- [ ] GREEN：新增模型/迁移/仓储及精确权限；模型字段唯一来源为代码；迁移前再次核对编号。降级有新状态时拒绝，不自动丢记录；角色脚本与迁移的授权保持一致，业务角色不扩大权限。
- [ ] Run 同一命令，Expected GREEN: 全部通过；另运行角色脚本测试及现有 integration schema 测试，拒绝把 SKIP 当作权限验证通过。
- [ ] 提交检查点：仅在用户明确授权时选择性暂存本任务文件，以 FR-ENTRY-030/033/036/037、NFR-SEC-003/004 说明目的；不包含无关部署脚本修改，不 push。

### Task 2: 身份、完整版本与 DTO

**Files:** Create `services/api/app/integration/consumption_version.py`、`services/api/app/schemas/integration_consumption.py`；Modify `services/api/app/integration/consumption_types.py`、`services/api/app/integration/executor.py`；Test Create `services/api/tests/unit/test_consumption_version.py`、`test_consumption_protocol.py`；Extend `services/api/tests/integration/test_integration_executor.py`。

**Interfaces:** Consumes: Task1 ConsumptionScope。Produces: `QueryKind = Literal["ordinary", "retry"]`；`DocumentCandidate(identity: tuple[Any, ...], document_id: str, version: str)`；`ProcessingMetadata(recordId: UUID, documentId: str, version: str, attemptId: UUID, attemptNumber: int, retryCount: int, retryLimit: int)`；strict ConfirmIn/FailIn（R1），ResultOut；`document_digest(settings: Settings, domain: dict[str, Any], identity: tuple[Any, ...]) -> str`、`version_digest(settings: Settings, domain: dict[str, Any], rows: Iterable[bytes]) -> str`。domain固定为target_id/schema/mode/main_table/identity_columns；version另包含主参与物理列和每个child的表/关联/参与物理列，不含显示别名。规范化字节在版本模块生成，不由route猜测字段。

- [ ] RED：`test_complete_content_version` 断言相同配置内容版本相同、只改 lines 版本不同；`test_line_group_and_no_time` 断言无时间 LINE_GROUP 完整组变化也不同；`test_same_content_rebuild_and_output_rename` 断言 R2 相同重建/别名/hidden切换沿用版本，真实同步时间变化产生版本。
- [ ] RED：`test_canonical_precision_and_order` 断言金额 1234.50、大整数、JSON键序、重复子行、时区等价一致，子行顺序不制造变化；`test_hidden_identity_not_exposed` 断言只返回 opaque documentId，业务字段与 processing 同名也保持原值。
- [ ] RED：协议参数化断言 UUID/64字符摘要/strict tenant、未知字段/业务JSON/errorCode 拒绝，错误只列受控字段名；普通/retry沿用原时间与分页校验。

```python
def test_complete_content_version(version_case):
    original, unchanged, changed_lines = version_case.hash_three_documents()
    assert original == unchanged
    assert original != changed_lines
    assert len(original) == 64
```

version_case 在本任务测试中提供相同主表、两行明细（数量2/5），第三份仅将数量5改6，通过真实摘要函数计算。
- [ ] Run: `uv run pytest tests/unit/test_consumption_version.py tests/unit/test_consumption_protocol.py tests/integration/test_integration_executor.py -v`。Expected RED: 新摘要/协议断言失败。
- [ ] GREEN：实现类型与纯摘要；在 executor 拆出 `async scan_documents(conn: AsyncConnection, schema: str, cfg: QueryConfig, q: ParsedQuery, rt: IntegrationRuntime, settings: Settings, target_id: int) -> AsyncIterator[DocumentCandidate]`、`async read_documents(conn: AsyncConnection, schema: str, cfg: QueryConfig, tenant_id: int, identities: list[tuple[Any, ...]], rt: IntegrationRuntime) -> list[dict]`。事务由调用方控制，两个函数只 SELECT；移除被替代的 LIMIT/OFFSET 路径并调整既有内部 executor 测试，不保留仅为旧测试存在的兼容入口。
- [ ] Run 同一命令，Expected GREEN: 原嵌套/金额/租户/空关系测试及新版本测试全部通过；TraceConnection 验证一响应主子摘要来自同一读视图、未读取未配置表/列。
- [ ] 提交检查点：授权后仅本任务文件，引用 FR-ENTRY-019/020/030/037。

### Task 3: 每应用上限与快照配置

**Files:** Modify `services/api/app/schemas/integration.py`、`services/api/app/services/integration_app_service.py`、`services/api/tests/integration/test_integration_apps.py`；Test Extend `services/api/tests/unit/test_consumption_protocol.py`。

**Interfaces:** Consumes: IntegrationApp.retry_limit。Produces: IntegrationAppIn/Out 的 `retry_limit: int`，严格0..100、默认3；现有 save_app/app_out 接口不改，更新仍用 revision。

- [ ] RED：`test_retry_limit_default_and_application_isolation` 断言 A/B默认3、A设2/B仍3，appid/密钥/授权/频率/并发未重置；`test_retry_limit_strict_range` 对 -1/101/1.5/true/"3" 返回422，对0和100接受。
- [ ] RED：`test_retry_limit_conflict_and_existing_snapshot` 断言旧 revision409，新应用值可见但已下发记录快照不变，耗尽不会因调高恢复；审计无明文secret。快照在本任务用仓储真实写入fixture验证，Task4再用实际首次查询签发复验。

```python
@pytest.mark.parametrize("value", [-1, 101, 1.5, True, "3"])
def test_retry_limit_strict_range(value):
    with pytest.raises(ValidationError):
        IntegrationAppCreateIn(name="A", retry_limit=value)
```
- [ ] Run: `uv run pytest tests/integration/test_integration_apps.py tests/unit/test_consumption_protocol.py -v`。Expected RED: retry_limit字段/保存行为断言失败。
- [ ] GREEN：在原 schema/保存/输出追加字段，复用旧修订和审计；不对已有记录批量 UPDATE 上限。
- [ ] Run 同一命令，Expected GREEN: 应用原有创建/轮换/停用/授权测试与新上限测试通过。
- [ ] 提交检查点：授权后引用 FR-ENTRY-034/041，不修改 OCR 或同步 runtime。

### Task 4: 有界过滤后查询、签发与分页

**Files:** Create `services/api/app/services/integration_consumption_query_service.py`；Modify `services/api/app/query_main.py`、`services/api/app/integration/executor.py`、`services/api/app/integration/auth.py`、`services/api/app/integration/consumption_types.py`；Test Create `services/api/tests/integration/test_integration_consumption_query.py`；Extend `services/api/tests/integration/test_integration_executor.py`、`test_integration_query_api.py`、`test_integration_auth.py`。

**Interfaces:** Consumes: 任务1仓储、任务2摘要/流/DTO、任务3应用上限、现有 ReaderPools/auth/quota。Produces: 通用入口校验 `async resolve_entry(db: AsyncSession, app: IntegrationApp, rule_code: str, tenant_id: int) -> tuple[SyncRule, SyncTarget, QueryConfig]`，替换原 ParsedQuery 形参并更新全部调用和auth测试，报告不构造虚假的分页请求； `async query_consumptions(session_factory: async_sessionmaker[AsyncSession], conn: AsyncConnection, settings: Settings, target: SyncTarget, cfg: QueryConfig, scope: ConsumptionScope, q: ParsedQuery, rt: IntegrationRuntime, kind: QueryKind, retry_limit: int, request_id: str) -> ConsumptionPage`；`ConsumptionPage(items: list[dict], processing: list[ProcessingMetadata], has_more: bool)`。将 request_id 传入 service，实际签发由此 service 提交；提交前序列化包含 requestId 和所有 processing 的最终响应并做完整字节校验。ConsumptionPage 增加 response_bytes: bytes，query_main 直接以该字节返回200，不重新序列化或二次保存。

- [ ] RED：写 `test_effective_pages_after_confirmed_prefix`、`test_confirm_page_then_query_first`，通过真实client断言100已屏蔽+101有效→100/1且hasMore真/假，确认100后page1剩1；retry做相同有效分页。
- [ ] RED：`test_repeated_queries_share_open_attempt` 断言两个副本同record/version/attempt，次数0、无结果不推断失败；`test_lookahead_and_failed_response_not_observed` 断言只签发实际返回页、空/413/504不创建已观察记录。
- [ ] RED：`test_scan_budget_fails_without_false_page` 断言超过5000预算返回413，未读全时不返回空页/错误hasMore；`test_final_state_race_is_conflict` 断言读候选后确认/删除，签发409且无部分提交。
- [ ] RED：`test_update_subrecords_snapshot_and_old_version` 断言并发更新不混主子/元数据，V2正常下发，旧待重试内容消失不返回V2冒充V1；测试只有DOCUMENT、只有LINE、没有时间、共有目标表。

```python
async def test_effective_pages_after_confirmed_prefix(consumption_query_case):
    page1, page2 = await consumption_query_case.read_after_prefix(confirmed=100, pending=101)
    assert (len(page1["items"]), page1["hasMore"]) == (100, True)
    assert (len(page2["items"]), page2["hasMore"]) == (1, False)
    assert len(page1["processing"]) == len(page1["items"])
    assert len(page2["processing"]) == len(page2["items"])
```

consumption_query_case 扩展现有 query_api_case，在本地目标表写入201份单据、通过真实仓储设置前100份成功，用实际HTTP客户端分别请求page1/2；不mock分页算法。
- [ ] Run: `uv run pytest tests/integration/test_integration_consumption_query.py tests/integration/test_integration_query_api.py tests/integration/test_integration_executor.py -v`。Expected RED: missing processing/retry端点或有效分页断言失败。
- [ ] GREEN：按§3.2/3.3实现，保持同目标读视图及最终签发锁。新 R1 顶层 processing 使原六字段断言需要明确更新，但不削弱原业务 JSON/类型/权限测试；pageSize<=500、完整子行和最终响应预算仍有效。
- [ ] Run 同一命令，Expected GREEN: 全通过；TraceConnection确认只读事务、候选批量<=100、状态查询有scope/有界键集，无目标临时表或无界NOT IN。资源失败后连接/并发占用可继续使用。
- [ ] 提交检查点：授权后引用 FR-ENTRY-016/019/020/030/032/037。

### Task 5: 成功/失败报告与跨副本幂等状态机

**Files:** Create `services/api/app/services/integration_consumption_service.py`；Modify `services/api/app/query_main.py`、`services/api/app/repositories/integration_consumption_repo.py`、`services/api/app/integration/logs.py`、`services/api/app/schemas/integration.py`；Test Create `services/api/tests/integration/test_integration_consumption_reports.py`。

**Interfaces:** Consumes: ConsumptionScope、ConfirmIn/FailIn、仓储及共享配额。Produces: `async report_result(db: AsyncSession, scope: ConsumptionScope, body: ConfirmIn | FailIn, outcome: Literal["SUCCESS", "FAILURE"], request_id: str) -> ResultOut`；service在响应中填requestId并负责状态/变更原子 commit，不读取目标业务数据。

- [ ] RED：`test_initial_failure_then_three_retries` 断言首次0，依次1/2/3、第三失败EXHAUSTED、无第4自动尝试；`test_retry_success_counts_once` 断言第二重试成功次数2且普通/retry均过滤。
- [ ] RED：`test_duplicate_report_on_two_replicas` 用 asyncio.gather 断言同failure只增1、重复返回duplicate；`test_opposite_result_conflicts` 断言同attempt相反结果409；`test_old_failure_cannot_overwrite_success_or_deleted` 断言成功/屏蔽不被旧失败复活。
- [ ] RED：`test_report_scope_auth_and_entry` 参数化普通/retry/confirm/fail停用401、收权403、取消404、跨app/tenant/rule/reference403，拒绝时不查询目标或写其他状态。
- [ ] RED：`test_commit_failure_and_sensitive_input` 断言状态依赖失败503/超时504、无假成功，未知恶意error/note仅字段级400；captured logs/记录/变更不含secret、完整Header、连接串或业务原文，确认/复核原事务仍成功。

```python
async def test_initial_failure_then_three_retries(consumption_reports_case):
    results = await consumption_reports_case.fail_initial_and_three_retries()
    assert [item["retryCount"] for item in results] == [0, 1, 2, 3]
    assert [item["status"] for item in results] == ["RETRY_PENDING"] * 3 + ["EXHAUSTED"]
    assert await consumption_reports_case.retry_items() == []
```

consumption_reports_case 使用普通查询的尝试0、每次真实retry-query签发的下一编号及fail接口，不能直接手写结果或仅改数据库次数。
- [ ] Run: `uv run pytest tests/integration/test_integration_consumption_reports.py tests/integration/test_integration_auth.py tests/integration/test_integration_quota.py -v`。Expected RED: 新端点/幂等计数断言失败。
- [ ] GREEN：实现R3及锁序，普通与重试结果复用原凭据/授权/共享配额。QueryLogEntry增加受控 operation 分类（query/retry_query/confirm/fail，默认query）以区分请求，使用Task1已有模型/迁移字段，修改 `services/api/app/integration/logs.py` 与 `services/api/app/schemas/integration.py`，不存处理正文。报告正文沿用手动strict解析/安全400错误，OpenAPI显式登记ConfirmIn/FailIn、ProcessingMetadata、ResultOut及409响应，不让FastAPI默认422改变本建议的报告协议。
- [ ] Run 同一命令，Expected GREEN: 并发与原配额测试通过；另 `test_operation_logs_do_not_change_existing_http_totals` 断言HTTP统计仍统计每个实际请求一次，新增操作可区分，item_count仅用于查询返回单据数。
- [ ] 提交检查点：授权后引用 FR-ENTRY-031/032/033/036/037；复用Task1的新迁移，不回改已合并迁移。

### Task 6: 管理操作、追加审计与真实监控

**Files:** Modify `services/api/app/routers/admin_integration.py`、`services/api/app/services/integration_consumption_service.py`、`services/api/app/schemas/integration_consumption.py`、`services/api/app/repositories/integration_consumption_repo.py`；Create `services/api/app/services/integration_consumption_monitor_service.py`；Test Create `services/api/tests/integration/test_integration_consumption_admin.py`、`test_integration_consumption_monitor.py`。

**Interfaces:** Consumes: Task1仓储及追加哈希链、Task2摘要/DTO、Task5报告状态机。Produces: `async update_record(db: AsyncSession, record_id: UUID, body: ConsumptionUpdateIn, admin_id: int) -> ConsumptionRecordOut`、`async delete_record(db: AsyncSession, record_id: UUID, revision: int, admin_id: int) -> ConsumptionRecordOut`、`async admin_fail_record(db: AsyncSession, record_id: UUID, body: ConsumptionFailIn, admin_id: int) -> ConsumptionRecordOut`；`async list_records(db: AsyncSession, filters: ConsumptionFilter) -> ConsumptionRecordsOut`、`async get_detail(db: AsyncSession, settings: Settings, record_id: UUID, change_page: int) -> ConsumptionDetailOut`、`async monitor_consumptions(db: AsyncSession, settings: Settings, filters: ConsumptionMonitorFilter) -> ConsumptionMonitorOut`。Filter/Out在本任务schema定义，字段严格按§4：ConsumptionRecordOut包含id(UUID)、app_id/app_name、tenant_id(十进制字符串)/tenant_name、rule_code/rule_name、document_id/version、status、retry_count/retry_limit/revision、error_code/note_code及四个时间；DetailOut包含record、changes、change_total/change_page、current_version/checked_at/chain_check；RecordsOut包含items/total/page/page_size；MonitorOut按§4字段且by_status始终包含全部五状态及零值。时间ISO带偏移，tenant筛选也用严格十进制字符串；不导入路由。实时核验在service内以短生命周期ReaderPools建立只读连接并finally关闭，最多2连接，不能阻止业务确认/复核。

- [ ] RED：`test_admin_success_note_failure_and_conflict` 断言耗尽人工成功不清零、备注保存RETRY_PENDING次数0、失败独立消费一次、旧revision409且状态不覆盖。
- [ ] RED：`test_delete_is_version_scoped_tombstone` 断言重复删除及迟到报告都不复活、日志清理不恢复、另一app和V2不受影响；直接检查target/ocr/sync_events内容不变。
- [ ] RED：`test_admin_session_and_append_audit` 断言普通owner/未登录所有管理路由401、CSRF有效控制、状态保存与追加变更原子，审计仅安全分类且次数/版本准确。
- [ ] RED：`test_observed_ten_records_six_three_one` 断言已观察10为6成功/3待重试/1未回报，跨副本不双计，原HTTP统计和SyncEvent积压不改变。
- [ ] RED：`test_current_retry_live_validation` 断言旧V1消失/已变V2不计当前retry，旧历史仍可查；目标故障/核验>5000时 current_retry_count=null且unavailable，不用0冒充；筛选/窗口和分页只含请求scope，无身份密文/密钥返回；详情chain_check结果准确且注明只检查当前分页与边界。

```python
async def test_observed_ten_records_six_three_one(consumption_monitor_case):
    result = await consumption_monitor_case.monitor_after_reports(success=6, failed=3, unreported=1)
    assert result["observed_total"] == 10
    assert result["by_status"]["SUCCEEDED"] == 6
    assert result["by_status"]["RETRY_PENDING"] == 3
    assert result["by_status"]["PENDING"] == 1
    assert result["exhausted_count"] == 0
```

consumption_monitor_case 通过实际query/confirm/fail建立10份记录，再重复向两个副本报告同一失败；monitor_after_reports调用实际admin监控接口。
- [ ] Run: `uv run pytest tests/integration/test_integration_consumption_admin.py tests/integration/test_integration_consumption_monitor.py tests/integration/test_integration_monitor.py -v`。Expected RED: 新管理路由和真实统计断言失败。
- [ ] GREEN：实现§4协议、R5受控备注、R6核验及历史；不对已消失业务数据伪造body，不对监控发起客户端重试或主动同步。
- [ ] Run 同一命令，Expected GREEN: 全部通过；真实数据库验证目标只读、变更追加及筛选范围，时间/依赖失败可定位。
- [ ] 提交检查点：授权后引用 FR-ENTRY-035/036/037/038，不扩大原应用密钥例外。

### Task 7: PC admin 页面与调用文档闭环

**Files:** Create `apps/web-admin/src/pages/sync/ConsumptionRecordsPage.tsx`、`ConsumptionMonitorPage.tsx`、`consumption-records.test.tsx`、`consumption-monitor.test.tsx`；Modify `apps/web-admin/src/pages/sync/IntegrationAppsPage.tsx`、`IntegrationCallExampleDialog.tsx`、`ApiDetailDrawer.tsx`、`QueryConfigEditor.tsx`、`QueryMonitorPage.tsx`、`src/services/integration.ts`、`src/App.tsx`、`src/layout/AdminLayout.tsx`、`src/i18n/integration.zh.ts`、`integration.en.ts`；Extend `src/pages/sync/integration-apps.test.tsx`、`api-detail.test.tsx`、`query-monitor.test.tsx`。

**Interfaces:** Consumes: 生成 components/paths 中 ConsumptionRecordOut、ConsumptionDetailOut、ConsumptionRecordsOut、ConsumptionMonitorOut 与 app retry_limit。Produces: `integrationApi.listConsumptions(query) / getConsumption(id, changePage) / updateConsumption(id, body) / failConsumption(id, body) / deleteConsumption(id, body) / consumptionMonitor(query)`，参数/返回类型从生成client获取；`integrationKeys.consumptions`、`consumption(id)`、`consumptionMonitor`。页面props使用interface，server state只存React Query，不复制密钥到持久storage。

- [ ] 先运行 `pnpm generate:api-client` 生成完整协议；Expected: openapi/openapi-integration及schema包含新operation/DTO，只由脚本生成，重新生成结果一致。
- [ ] RED：`shows_scoped_versions_and_preserves_business_data_boundary` 断言真实分页filter发送app/tenant/rule/version、正确计数、详情/备注/成功反馈；`cancel_delete_sends_no_request` 断言取消不调用、确认文案准确、删除后刷新、无恢复清零按钮。
- [ ] RED：`keeps_filter_context_when_linking_exhausted_and_app` 断言监控A仅两份耗尽且导航保留scope，6/3/1及null核验显示，不把HTTP200/SyncEvent积压当处理成功。
- [ ] RED：`retry_limit_is_per_app_and_new_records_only` 断言表单默认3、A2保存、B不变、0说明、非法值字段错误；`handles_loading_empty_failure_conflict_and_pending_in_both_languages` 断言中英各状态、409刷新、防重复提交及备注文本不执行HTML。

```tsx
test("cancel_delete_sends_no_request", async () => {
  const { user, deleteRequests } = renderRecordsPage();
  await user.click(await screen.findByRole("button", { name: "删除" }));
  await user.click(screen.getByRole("button", { name: "取消" }));
  expect(deleteRequests).toHaveLength(0);
});
```

renderRecordsPage 在本任务test内复用现有router/React Query/API边界替身，渲染一条待重试记录的真实页面；deleteRequests只记录外部HTTP删除请求，不mock组件或内部状态机。
- [ ] Run: `pnpm --filter @saiflow/web-admin test src/pages/sync/consumption-records.test.tsx src/pages/sync/consumption-monitor.test.tsx src/pages/sync/integration-apps.test.tsx src/pages/sync/api-detail.test.tsx src/pages/sync/query-monitor.test.tsx`。Expected RED: 新导航/表单/页面断言失败。
- [ ] GREEN：接入两个路由/菜单，使用现有Page/ErrorText/ConfirmButton/useSubmit及主题，修改原应用与文档组件；失败时不虚报保存，冲突不自动覆盖。
- [ ] Run 同一命令及 admin lint/build，Expected GREEN: 通过；原完整appSecret/tenant授权对/内部id/成员数展示不回归。Windows无pnpm时使用已核实 `npm exec --yes --cache "./temp/npm-cache" --package=pnpm@12.11.2 -- pnpm ...`，内部generate.sh若需要pnpm在PATH，先通过同一包环境执行，不手改生成物绕过。
- [ ] 启动 admin dev server，在浏览器测试黄金路径、双语、空/失败/冲突、取消删除、耗尽人工成功、过滤跳转、原应用/规则/查询监控；截图只存temp。若浏览器或服务不可用，明确未覆盖，不以unit/typecheck代替交互验收。
- [ ] 提交检查点：授权后仅本任务及生成产物，引用 FR-ENTRY-027/029/039/040/041，保留所有无关支付/文档变更。

### Task 8: 全量验证、产品文档同步与收尾门禁

**Files:** Modify `docs/10-product/Glossary.md`、`docs/30-design/Data-Model.md`、`docs/30-design/Architecture.md`、`docs/30-design/adr/ADR-013-integration-query-service.md`；Generated `docs/30-design/openapi.json`、`openapi-integration.json`、`packages/api-client/src/generated/schema.ts`；Create本 change `verification.md`。产品文档同步属于后续行为实现的完成条件；本阶段仍只写plan，不现在修改这些文档。

**Interfaces:** Consumes: 任务0规格与任务1..7实现/测试。Produces: FR/AC→测试→结果/未覆盖的证据表；产品实体/术语与只读目标、受限系统状态写入边界一致，不在docs写运行SHA或测试条数。

- [ ] 验证49个原AC逐一有真实测试或明确未覆盖；R1..R6批准后新增AC也进入映射。版本/配额/角色脚本/管理双语均不得只靠静态自审。
- [ ] 在 services/api 运行 `uv run ruff check .`、`uv run ruff format --check .`、`uv run pytest -v`，使用符合 tests/db_target_guard.py 的本地测试库并设置 REQUIRE_INTEGRATION=1；Expected: 全部通过、关键integration无跳过。不能连接TEST或生产数据库跑迁移/清理夹具。
- [ ] 根目录运行 `pnpm -r lint`、`pnpm -r test`、`pnpm -r build`、`pnpm generate:api-client` 及生成一致性检查；Expected: 全通过，生成二次无变化。保留并报告与本改动无关的失败，不借机改支付功能。
- [ ] 运行 `bash scripts/tests/db-roles.test.sh`、现有脚本测试和 `bash scripts/check-no-secrets.sh`；query-deploy角色动态测试按本地TEST_DB_*环境运行，不把静态脚本通过当作运行账号权限已证实。保持原Compose/Caddy双副本路由，无需新端口/容器/口令。
- [ ] 完成任务7浏览器实测；单副本切换、混合普通/retry/report合计限流、数据库/配额故障在隔离测试栈验证，Expected: 另一副本按容量工作、共同故障503、无永久并发占用。未获TEST发布授权时不操作远程环境。
- [ ] 独立审查整个本 change 差异和Review Focus；不可用时明确自审及限制。修复严重问题需独立RED/GREEN并再次全量验证，不跳过hooks或伪造review。
- [ ] 同步术语“下游处理记录/处理尝试/成功确认”，区分OCR确认和同步记录；实体文档只登记实体职责，字段以ORM为准；ADR-013更新系统状态写入范围与本方案内容版本/有界扫描取舍，不扩大目标库写权限。
- [ ] 在 verification.md 写证据、已批准取舍、已知边界及未覆盖；本地完成不等于已发布。只有用户单独授权才新建选择性提交/推送develop/触发TEST；不重复使用旧部署授权，不自动归档前置changes。

## 6. 原 49 个 AC 的覆盖清单

以下每组精确指原delta中的编号；实现后verification逐条列测试名与结果，不用此表替代实测。

| 原 AC | 任务/验证重点 |
|---|---|
| AC-FR-ENTRY-016-03/04/05/06 | 4/5，共表历史、同步状态独立、删除入口、再次发布不清状态。 |
| AC-FR-ENTRY-019-03/04/05 | 2/4，精度、嵌套示例、独立元数据与隐藏身份。 |
| AC-FR-ENTRY-020-01/02/03/04/05 | 4，100/1、边界、同视图、过滤前缀、确认后page1。 |
| AC-FR-ENTRY-030-01/02/03 | 1/2/4/5，scope/版本隔离、迟到旧版本、明细更新。 |
| AC-FR-ENTRY-031-01/02/03 | 4/5，双副本成功过滤、重复/未回报、重试成功。 |
| AC-FR-ENTRY-032-01/02/03 | 4/5，首次失败0、独立retry集合、重复读取与旧数据消失。 |
| AC-FR-ENTRY-033-01/02/03/04 | 1/5，三次耗尽、并发去重、不同尝试/成功、耗尽重放。 |
| AC-FR-ENTRY-034-01/02/03 | 3/7，各应用配置、严格输入、修订冲突与审计。 |
| AC-FR-ENTRY-035-01/02/03 | 6/7，人工成功、备注无计次、并发冲突。 |
| AC-FR-ENTRY-036-01/02/03 | 1/5/6/7，软屏蔽、重复/迟到、副本/应用/新版本隔离。 |
| AC-FR-ENTRY-037-01/02/03/04 | 1/2/4/5/6，认证授权、引用防越权、失败回滚、日志载荷安全。 |
| AC-FR-ENTRY-038-01/02/03 | 6，耗尽筛选、6/3/1、历史与实时retry不混淆。 |
| AC-FR-ENTRY-039-01/02/03 | 6/7，版本管理、耗尽人工成功、取消/确认删除。 |
| AC-FR-ENTRY-040-01/02 | 6/7，独立指标、精确scope跳转。 |
| AC-FR-ENTRY-041-01/02/03 | 3/6/7，配置不重置、双语及错误/等待、独立会话及安全显示。 |

## 7. 当前阶段交付与下一阶段门禁

负责人已于 2026-12-10 确认 R1..R6 和 Task 0..8，批准行为已补入 delta spec。Task 0..7 已完成定向 TDD；Task 8 于 2026-12-11 完成本地全量复核、61 项 AC 映射、产品文档同步及自审，实际证据与未覆盖项见 [verification.md](verification.md)。

后端最终全量 2487 passed / 1304.18s，前端最终全量 1304 passed，lint/typecheck/build 均通过，本地模拟 API 浏览器 12 项交互通过。后端首轮的六项旧迁移 head 预期已适配，最终自审发现的真实数组绑定/编码问题已 RED→GREEN；JSONB/六种数值数组两模式、再次发布和双规则/双应用完整组合共 17 项通过，真实权限/Caddy 编译 6 项通过。保留三条既有前端 lint 警告；未执行真实 Caddy 容器故障切换或 TEST 联调，仅有作者自审。没有提交、推送、部署或归档；旧授权不延续，本地通过不能替代环境验收或独立审查。
