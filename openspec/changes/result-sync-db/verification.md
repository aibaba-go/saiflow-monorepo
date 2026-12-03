# result-sync-db 验证记录

日期：2026-12-03。工作区：`develop`，基准提交 `44861f35fe0fe8a5ea52c45b56227441317ea993`。TEST 最终部署 `ef82326c6f06ab629c4f3dbd058d1838f594c947`，完整 CI、真实功能走查、修复后两库备份/上传/隔离恢复与最终页面试运行均已通过，可以交由负责人验收；未部署生产、未合并 main、未归档。下文“本地验证时点”及其 AC 表保留历史限制，后续 CI/TEST 证据以上方发布阶段为准；不宣称独立审查或所有生产部署门禁已满足。

## TEST 发布阶段

- 用户授权：部署 TEST、完整测试并修复；不包含生产发布、main 合并或 OpenSpec 归档。
- 功能提交 `73a08aba3792cb26bd02c3714cadfe2114d9d9d5`，已快进推送 `origin/chore/ai-workflow-v2`；预先存在的 `docs/10-product/User-Manual.md` 未暂存或修改。
- CI `46998158551` 发现新跟踪脚本 `scripts/tests/sync-db.test.sh` 的 Git 执行位为 100644；本地 RED 33/34，改为 100755 后 GREEN 34/34。仅执行位修复提交 `3ad4a2ac4478237e128f7e4649bbd5ad1a7d6ca7` 已推送。
- CI `46998725721`：contract、scripts（含真实 shellcheck）、frontend、stack（真实 Linux Compose/迁移/恢复演练）成功；backend 失败，未绕过 CI 门禁或手动发布。
- backend 集中失败起点为同步目标 host 检查：`localhost` 解析包含 `::1`，Python 将其同时标记为 reserved 与 loopback，原保留地址拒绝逻辑阻断平台数据库。真实 localhost 单元/集成 RED 2 失败 / 14 通过；只为精确平台主机增加回环例外，外部 allowlist 的 IPv6 回环、组播、链路本地、未指定和其他保留地址仍拒绝。定向 GREEN 26/26；完整后端 Ruff 检查与格式通过，pytest 2055/2055 通过（775.79 秒，退出 0；`temp/result-sync-db/ci-ipv6-full-suite.log`）。本地 PostgreSQL 仅 IPv4 监听，不能以其证明 CI Docker 的 IPv6 连通性，须由新提交 CI 复核。
- IPv6 修复提交 `9803a8654b7e6b11a13f20f0c641d01a7cb797d0` 的 CI `47003017896`：2054 通过 / 1 失败（415.99 秒）；所有同步连接、权限与进程用例成功。唯一失败是主机变更测试把 CI 原主机 `localhost` 改成同一个 `localhost`，正常维护返回 200，测试却期待位置改变 409。只将变更主机改为保留测试域名 `changed-sync.invalid`，并断言位置确实变化；生产逻辑未改。定向目标/规则 GREEN 37/37（31.44 秒），完整 Ruff 通过；测试修正提交 `13f69dbb92ec01420d01e908cdceef7b828059a4` 的 CI `47004373347` 五项全部成功，本地完整后端 2055/2055 通过（742.06 秒，退出 0）。
- Actions Deploy `47005692771` 在 TEST 成功部署 `13f69dbb92ec01420d01e908cdceef7b828059a4`；API、OCR、reminders、sync 与三前端镜像均为该 SHA，三站健康及外部数据库端口检查成功，无 production-forwarding。独立同步写入密码放入服务器环境文件及 GitHub `test` Environment Secret；DATA_SOURCE_KEY 未改，未输出凭据。短期平台管理员通过原生 CLI 创建并正常界面登录，原管理员未改。
- 已创建独立合成用户/个人与两级复核租户（46/47），没有对象存储路径、OCR/LLM/LINE/邮件调用；只修正本次合成数据的整数 seq，不修改已有真实数据。使用真实结果保存、确认、复核与删除服务完成下述链路；另有独立正式 sample 用于预览/回滚试运行。所有演示规则限定在合成租户，交付时均暂停，运行设置已恢复默认值。
- TEST 发布前真实备份/上传/隔离恢复已成功：`saiflow-20261203T001216Z.dump`（250759 字节）上传到既有 `gs://saiflow-db-backup/test/`，throwaway PostgreSQL 恢复并确认 `saiflow_v3.alembic_version` 一行，退出 0（`temp/result-sync-db/test-baseline-backup-restore.log`）。此时只有业务库，不能替代部署后的业务+同步多库演练。
- TEST 备份 timer active，每天 04:00 CST（03:00 曼谷）。备份身份查询桶生命周期被 `storage.buckets.get` 拒绝，未换身份或扩大权限；生命周期元数据尚未证实。

## TEST 真实功能走查（13f69db）

正常管理界面登录与操作，真实 API、PostgreSQL 和已部署独立 sync 容器；没有模拟响应。内嵌浏览器处于 hidden，DOM 操作与结构检查可用，但截图返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，本轮不声称完成视觉截图验证；本地此前截图不替代本轮 TEST 渲染证据。

| 验证项 | 实际结果与证据 |
|---|---|
| 默认同步库 | `postgres:5432/saiflow_sync`、专用 writer；七项真实连接/权限检查通过后在界面保存。返回 `password_configured=true`，不回显口令或密文 |
| 引用位置与凭据 | 改主机返回 409 `sync_target_location_in_use`，列出四条引用规则；留空口令正常保存，原凭据复用 |
| 字段向导 | 表头 + 明细两步、名称自动匹配、关联列固定；样例显示 `03/12/2569 → 2026-12-03`，`1,234.50 → 1234.50`，明细 seq 为 1/2 |
| 字段试运行 | 界面报告写入表头 1 / 明细 2，并全部回滚；真实查询四张目标表均为 0 行（`test-field-dry-run-rollback.log`） |
| SQL 向导与试运行 | 自动生成 `src_document` / `src_goods__line_items` INSERT/DELETE；界面展示强类型源列、样例行与 SQL；试运行 1+2 行，真实目标表均为 0 行（`test-sql-dry-run-rollback.log`） |
| 个人确认 | 两规则 WRITE 成功，耗时 0.282 秒，两个目标模式各表头 1 / 明细 2；真实日期、金额、序号正确（`test-personal-confirm.log`、`test-personal-written.log`） |
| 两级终审 | 确认后 PENDING_L1、一级后 PENDING_L2，均无事件；最终级 CONFIRMED 后两规则成功，耗时 0.155 秒（`test-review-confirm.log`、`test-review-l1.log`、`test-review-final.log`） |
| 补数幂等 | 仅合成租户 #46 的个人/sample；两模式各两事件成功。已有个人行删除 1+2 后重写 1+2；目标 PK 无重复（`test-backfill-idempotent.log`） |
| 暂停与总开关 | 暂停规则和关闭消费总开关后补数，均保留 PENDING、attempts=0；恢复后成功，总开关已恢复 |
| 同步库停用 | 停用后补数返回 409 `sync_target_disabled`；随后恢复 ENABLED |
| 故障隔离与事务 | 仅在自建演示明细表加 NOT VALID CHECK，拒绝个人任务重写；个人字段事件 FAILED/23514，sample 与 SQL 独立成功；原表头及明细保持完整（`test-failure-rollback.log`） |
| 界面手动重试 | 删除本次 CHECK 后点击失败行“重试”；新事件 17/RETRY 成功，原失败 13 保留；重试次数设置已恢复 |
| 版本与冲突 | 编辑产生 v2，v1 保留；同 revision 再保存返回 409 `sync_revision_conflict`。复制遵循现有默认 ACTIVE，本次立即限定为终审租户并暂停；无业务确认发生在临时复制窗口 |
| 界面删除同步记录 | 选中个人两模式记录；预览扩展为 9 条历史、1 个任务；确认后进度 2/2 完成。个人目标行与历史清除，SaiFlow 仍 CONFIRMED、official_at 与两份结果版本不变（`test-manual-delete-target.log`、`test-manual-delete-source.log`） |
| 删除 SaiFlow 结果 | 真实删除合成终审结果，两个 REVOKE 成功，耗时 0.167 秒，各删除表头 1 / 明细 2；official_at 清空（`test-review-revoke.log`） |
| 授权与 CSRF | TEST 未携带会话请求 401，无 CSRF 写请求 403；普通用户所有同步端点拒绝由完整 CI 真实集成用例覆盖 |
| 收尾状态 | 四条规则均暂停，默认运行设置恢复；overview 总记录 10、失败 0。规则/设置/记录详情与删除进度页面结构已验证（`test-final-rules-snapshot.txt`）；控制台只有预期 401/403/409 请求，无 JS 异常 |

以上日志均在 `temp/result-sync-db/`，不含凭据。

### TEST 多库备份发现与修复

- 首次真实多库演练失败：只生成 `saiflow-20261203T010517Z.dump`，缺少同步库备份（`test-multidb-backup-restore.log`）。哈希确认服务器与提交脚本一致，排除旧脚本/交付遗漏；数据库目录确有 `saiflow_sync`。
- 真实只读 Docker 复现：继承 stdin 的 `docker compose exec -T` 吞掉循环余下数据库名称，只打印 saiflow；给调用 stdin 接 `/dev/null` 后两库均遍历（`test-docker-stdin.log`）。
- fake docker 的 pg_dump 分支按真实 Docker 行为消费 stdin；未修复备份脚本时 RED 21 通过 / 8 失败，包括多库遗漏与失败库未处理。只隔离 pg_dump stdin，GREEN 29/29；14 份完整脚本回归 313/313，退出 0。没有改 CI/部署工作流或绕过门禁。
- 修复提交 `ef82326c6f06ab629c4f3dbd058d1838f594c947` 的 CI `47009890237` 五项全部成功：后端 2055/2055（531.30 秒）、前端 workspace 1142/1142、完整脚本 313/313、真实 shellcheck、契约生成与 Linux Compose 业务库恢复演练均通过（`ci-47009890237-full.log`）。本地在同一提交再次执行 14 份脚本回归 313/313（`test-ef82326-*.log`）。
- Actions Deploy `47011228575` 成功，精确部署该 SHA 到 TEST。部署的迁移前门禁已生成并上传同一时点的 `saiflow-20261203T012720Z.dump` 与 `saiflow_sync-20261203T012720Z.dump`；三站页面/数据库健康与版本一致，外部 5432 关闭（`deploy-47011228575-full.log`）。
- 最终真实两库演练通过：`saiflow-20261203T012811Z.dump`（279858 字节）和 `saiflow_sync-20261203T012811Z.dump`（9268 字节）分别通过既有备份身份上传到既有 TEST 桶前缀；同一轮两份非空 dump 均在 throwaway PostgreSQL 成功恢复，业务库迁移版本一行，同步库 pg_restore 成功，退出 0（`test-final-multidb-backup-restore.log`）。没有恢复到 live 数据库，演练容器由原脚本清理。
- 最终所有应用镜像均为该 SHA，PostgreSQL 无 published port、备份 timer active，sync 容器日志只有正常启动 INFO（`test-final-deployed-state.log`）。桶 30 天生命周期仍因既有身份缺少 `storage.buckets.get` 未核验，未重试其他身份或扩大权限。
- 重部署前只读最终快照：两模式各仅 sample 表头 1 / 明细 2，日期/金额/序号正确；personal 源仍 CONFIRMED、同一 official_at、两份结果版本，目标与历史已清除；review 源 UNREVIEWED、无结果版本，目标已撤销；10 条历史全部 SUCCEEDED，仅 sample 两份同步状态。只读断言均通过（`test-final-target-before-redeploy.log`、`test-final-source-before-redeploy.log`）。规则四条 PAUSED、运行设置原值与 overview 保存于 `test-final-api-before-redeploy.json`；完整脱敏 TEST API 操作证据保存于 `test-functional-api-evidence.json`。

### 最终 TEST 交付核对

- 新 SHA 上重新加载真实界面，分别从保存的字段/SQL 规则进入试运行，选择自有正式 sample；两模式均显示表头写 1 / 删 1、明细写 2 / 删 2且全部回滚，SQL 页面显示强类型 `src_document` 与 `src_goods__line_items`（`test-final-field-ui.json`、`test-final-sql-ui.json`）。未保存草稿、未启用演示规则，最终浏览器控制台无错误或警告。
- 页面试运行后只读断言仍通过：四表仅 sample 1+2 行，personal 官方结果/版本保留，review 撤销完成，10 条成功历史、两份 sample 同步状态不变（`test-final-target-assert.log`、`test-final-source-assert.log`）。四条规则 PAUSED、目标 ENABLED、运行设置默认值，overview 失败 0（`test-final-api-after-redeploy.json`）。
- 短期管理员 `sync-test-20261203` 已由原 CLI 停用，会话请求已返回 401（`test-admin-disabled.log`、`test-admin-session-revoked.json`）。loopback 凭据桥已停止，本次两份本地私有口令文件已移除；服务器环境变量、GitHub TEST Secret 与 UI 加密连接保持正常，原管理员未修改。
- 可以通知负责人在 TEST 管理后台“数据同步”验收，四条演示规则仍暂停，个人样例可直接回滚试运行。限制如实保留：本轮 native hidden 无视觉截图、桶生命周期元数据未核验、独立审查未完成；这些不被 CI/作者自查替代，不宣称 merge-ready。

### TEST 反馈复核：确认后未自动同步（FR-ENTRY-011）

- 2026-12-03：[当前 TEST 发布](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47060232269) 的 `1525f9d53bda9b7735dfd923dc17bb32c6a74e61` 确认启动同步容器，管理站 API 与业务库健康。此证据不等于受影响任务当时已被消费。复核时无可用管理员会话；运行设置请求返回 401，尚未获取具体任务的同步记录。
- 本地运行实际同步循环，以替身替代数据库连接和单轮消费，不发送 PostgreSQL 通知；相邻两轮实测相隔 5.000 秒。只覆盖默认等待与再次调度，不覆盖 TEST 实况、数据库查询或目标库写入。
- 先针对同一任务 ID 和同一规则只读核对 `CONFIRM`、`BACKFILL` 的时间、状态、尝试次数、错误及是否曾清除历史。若无 `CONFIRM` 且历史未清除，对照 `official_at`、正式确认版本的模板、任务租户和规则在该时点的状态；确认和补数使用不同的模板关联只是一个待证假设。若有 `CONFIRM` 持续待处理且尝试为 0，核对总开关、规则、同步库状态和同步进程日志；若已尝试，按错误或步骤写入行数定位。
- 验收仍按 AC-FR-ENTRY-011-01/02：使用匹配启用规则的授权 TEST 样例，不点补数，确认或末级复核后验证 `CONFIRM` 与目标行写入；若确认为轮询故障，另用隔离 PostgreSQL 验证不发通知也能消费队列。已受影响任务的原因、修复及复验均待完成；不据此改轮询间隔、启停规则或补写历史。

## 本地验证时点结论

- 后端分阶段单元与真实 PostgreSQL 集成测试、web-admin 前端回归和真实浏览器联调已有证据。
- 全工作区前端 1142 项、脚本回归 311 项、web-admin 构建及 API 生成一致性已验证。包含最终修正的后端全量首次为 2048 通过 / 1 失败（既有 `test_password_check_does_not_block_event_loop`，329 ms > 300 ms）；未改代码或门槛的安静重跑为 2049 / 2049 通过，791.82 秒，退出 0。该耗时用例在本机全量中偶发超限，根因未定位。本节不能视为最终验收通过。
- 整分支已做作者自查，并完成两项重要发现的 TDD 修正；独立审查工具被明确禁用，未更换工具、代理类型或渠道绕过，独立审查仍是合并前未满足的门禁。
- 本机没有 Docker 和 shellcheck，Compose 启停、实际容器角色初始化、全库备份/恢复与 shellcheck 尚未实测，不得把脚本 fake 测试当作这些验收的替代。

## 浏览器走查

使用真实 Vite 代理 → Uvicorn API → PostgreSQL → 独立同步进程，未覆盖或模拟 `fetch` 响应。业务库为 `127.0.0.1:55432/saiflow_test_sync_browser`，同步库为 `saiflow_sync_browser_test`，账号为独立非管理员写入角色。启动前使用 `tests.db_target_guard.check_settings` 校验，建库脚本拒绝覆盖既有业务库。未配置 GCS、LINE、OCR、LLM 和邮件凭据，未运行 OCR 或提醒进程。

Windows 本地启动采用 `asyncio.SelectorEventLoop` 与项目 `.venv` Python，运行现有 `create_app` / `_sync_worker(True)`；因没有 uv，不改变生产 CLI 或容器启动方式。使用现有集成样本构建器准备一份正式 PO 样本和另一份未确认 PO；为实际确认接口补齐正常个人订阅。没有绕过确认服务或同步进程。

| 步骤 | 实际操作与结果 | 截图/证据 |
|---|---|---|
| 1 | 管理员真实登录，点击“添加默认同步库”；主机/端口取真实后端配置，默认库名与账号正确 | `temp/result-sync-db/screens/26-01-default-target.png` |
| 2 | 仅将库名、写入账号改为隔离的浏览器测试目标；真实连接、非管理员、权限及业务库 CONNECT 拒绝检查全部通过后保存 | `temp/result-sync-db/screens/26-02-connection-checks.png` |
| 3 | 向导选择 PO 模板、表头 + 明细、`po_header` / `po_lines`、`items.goods`、字段模式 | `temp/result-sync-db/screens/26-03-field-preset.png` |
| 4 | 加载正式样本；给日期添加 DMY/泰历解析，给金额选择 `summary.grand_total`；真实试运行显示表头 1 行、明细 2 行、日期 `2024-03-15`、金额 `1234.51`。试运行后两张目标表计数均为 0 | `temp/result-sync-db/screens/26-04-field-dry-run.png` |
| 5 | “保存并启用”；通过实际已认证 `PATCH /api/v1/ocr/jobs/{id}/result` 确认另一份 PO，响应 200、阶段 CONFIRMED。独立同步进程将事件处理为 SUCCEEDED，真实目标库有表头 1 行、明细 2 行 | `temp/result-sync-db/screens/26-05-worker-success.png`；`temp/result-sync-db/browser-confirm.log`；`temp/result-sync-db/browser-target-written.log` |
| 6 | 新建两步骤 SQL 规则，在编辑器点击“生成示例 SQL”；引用真实 `src_document` / `src_items__goods` 及 `sys__job_id` 列，不手写 JSON 提取 | `temp/result-sync-db/screens/26-06-sql-example.png` |
| 7 | 对正式样本进行真实 SQL 回滚试运行，两个步骤成功且返回类型化视图。已写入的真实 PO 仍保持 1/2 行与原值，样本未落库；SQL 规则保存为暂停，避免与字段规则向相同表同时写同一份任务 | `temp/result-sync-db/screens/26-07-sql-dry-run.png`；`temp/result-sync-db/browser-target-after-sql-dry-run.log` |
| 8 | 同步记录选中成功事件，先预览：1 条记录、1 个任务、1 个目标库，并明确保留 SaiFlow 结果 | `temp/result-sync-db/screens/26-08-delete-preview.png` |
| 9 | 确认删除；独立同步进程消费 PURGE，页面通过新事件 ID 查询展示完成。目标两表均为 0、同步历史为 0、业务库两份结果仍 CONFIRMED 且 official_at 存在、结果版本仍为 2 | `temp/result-sync-db/screens/26-09-delete-complete.png`；`temp/result-sync-db/browser-delete-evidence.log` |
| 10 | 真实健康页显示 Backend OK、同步总开关开启、0 条记录/失败、目标连接正常 | `temp/result-sync-db/screens/26-10-health.png` |

业务任务：`0a95c44e-6aa0-42ec-bef8-b6467fef6964`；正式样本：`854b51ba-d6e6-46df-90f6-f007e2b38d2e`。界面控制台只有登录前 `/admin/me` 的预期 401，没有应用异常或 React 警告。浏览器自动化曾因等待错误文案及 Cascader/Select DOM 定位错误而超时；改为等待实际状态并限定真实 input/选项，不修改生产代码。确认接口首次因样本没有订阅被正确拒绝 402，补齐正常测试订阅后成功；只读核对首次使用错误 schema 被拒绝，改用 `app.db.SCHEMA` 核对，不修改业务实现。

真实服务和同步进程在走查结束后停止，避免与完整后端回归争用。临时环境文件与会话令牌不进入版本控制；本文件不记录口令或令牌。

## 分阶段回归

- Task 25 真实事件 API：21 项通过（35.64 秒），包括 300 个真实任务/目标行的删除、精确 ID 查询、100 ID 上界、失败 PURGE 的新事件 ID 重试。
- Task 23/24 回归：字段映射 9 项、SQL 编辑器 5 项通过，覆盖常量字典 fallback 为 0 的编辑与无效 JSON 保留、真实视图别名插入。
- web-admin 最近完整回归：24 文件 / 145 项通过；lint、TypeScript 与 Vite build 通过。
- Task 25 浏览器 fetch fixture 另覆盖 busy 409、网络失败不能判为删除成功、失败重试、300 条影响预览和退出登录的私有概览边界。这些是 UI 证据，不替代上面的真实后端走查。
- 先前完整后端回归：2038 通过 / 1 失败（805.82 秒）；失败为既有 `test_review_fixes.py::test_password_check_does_not_block_event_loop` 的 300 ms 时间门槛，测得 343 ms。原实现未改、隔离重跑通过；最终安静全量结果见下表，未降低门槛。

## 最终回归与 AC 追溯

### 最终命令与结果

前端命令中的 `pnpm` 均由 `npm exec --cache ./temp/npm-cache --yes --package=pnpm@12.11.2 -- pnpm` 启动，没有全局安装或降级。后端命令在 `services/api/` 内，先加载仅本地的测试环境，再使用项目 `.venv` Python；缺少 uv 不改变生产启动命令。

| 检查 | 命令 / 实际结果 | 证据 |
|---|---|---|
| 最终后端 | `python -m ruff check . && python -m ruff format --check . && python -m pytest -v`；Ruff 通过，409 文件格式正确；pytest 2048 通过 / 1 失败，770.67 秒，退出 1。唯一失败：`test_review_fixes.py::test_password_check_does_not_block_event_loop`，329 ms > 300 ms | `temp/result-sync-db/final-backend-suite.log`；任务 b0v1dq739 退出 1 |
| 最终后端重跑 | 同一命令，不改代码、测试或门槛，无其他服务/测试并行；Ruff 通过，409 文件格式正确；pytest 2049 / 2049 通过，791.82 秒，退出 0 | `temp/result-sync-db/final-backend-suite-retry.log`；任务 b9hmrid2z 退出 0 |
| 最终失败用例隔离重跑 | `python -m pytest tests/integration/test_review_fixes.py::test_password_check_does_not_block_event_loop -v`；1 项通过，2.01 秒，退出 0；没有修改认证代码或 300 ms 门槛，不替代完整套件失败结果 | `temp/result-sync-db/final-auth-isolated.log` |
| 前一轮安静后端 | 2044 / 2044 通过，758.44 秒，退出 0；未包含其后新增的 5 个位置保护/未引用边界用例 | `temp/result-sync-db/task27-backend-suite.log` |
| 最终目标/规则接口 | 37 / 37 通过，41.51 秒，退出 0；四种位置变更、三种规则状态、未引用目标换库均覆盖 | `temp/result-sync-db/final-target-green.log` |
| web-admin | `pnpm --filter @saiflow/web-admin test`；24 文件 / 151 项通过，25.02 秒，退出 0 | `temp/result-sync-db/final-ui-green3.log` |
| 全工作区前端 | `pnpm -r test`；api-client 5（0.233 秒）、ui 210（17.00 秒）、line-mini 446（51.58 秒）、web-admin 151（62.86 秒）、web-pc 330（93.04 秒），共 1142 项通过，退出 0；各包并行耗时不相加 | `temp/result-sync-db/final-workspace-test.log` |
| 全工作区 lint | `pnpm -r lint`；退出 0；共享包同时执行 TypeScript 检查；有 3 个未改动报表页面的既有 Hook 依赖警告，无错误 | `temp/result-sync-db/final-workspace-lint.log` |
| 管理后台构建 | `pnpm --filter @saiflow/web-admin build`；TypeScript 与 Vite 通过，退出 0；Vite 1.26 秒，有大 chunk 警告，不称作零警告 | `temp/result-sync-db/final-admin-build.log` |
| 脚本回归 | 全部 `scripts/tests/*.test.sh`，14 文件 / 311 项通过，退出 0；含 sync-db 17、db-roles 10、compose-config 108、backup 28、restore-check 15 | `temp/result-sync-db/final-*.test.sh.log`；其 Docker/GCS 调用为 fake，不是实际部署/上传 |
| API 生成一致性 | `python -m app.export_openapi ../../docs/30-design/openapi.json` 后运行 `openapi-typescript`；OpenAPI、API-Spec、生成 schema 三份 SHA256 前后相同 | `temp/result-sync-db/final-generated-before.txt`、`final-generated-after.txt` |
| OpenSpec | `openspec validate result-sync-db --strict`；`Change 'result-sync-db' is valid`，退出 0；位置保护拆成独立 requirement，修正严格模式的过长文本警告 | 最终严格校验命令输出 |
| 工作区 | `git diff --check` 退出 0；HEAD 仍为基准提交，未暂存、提交、推送、部署或归档 | 本会话 git 输出 |

脚本 311 项分布：backup 28、check-generated-clean 6、check-no-secrets 5、compose-config 108、db-roles 10、executable-bits 33、remote-deploy 32、require-ci-success 6、require-deploy-branch 7、restore-check 15、secrets-perms 15、smoke-check 4、sync-db 17、workflow-config 25。生成一致性验证不是“生成文件与 HEAD 无差异”：本功能仍未提交，不能通过暂存/提交来伪造 generated-clean。

### 最后一轮修正与真实浏览器复核

| 发现 | RED → GREEN / 实际边界 | 证据 |
|---|---|---|
| 引用中的同步库可被重定向 | 后端四例 RED：合法换库返回 200，其他位置变更先返回连接 422；界面 RED：位置可编辑。保存现在在原有锁内、口令/网络检查前拒绝位置变更，返回 409 与引用规则。ACTIVE、PAUSED、DISABLED 引用都受保护；未引用目标仍可改位置，名称/凭据/SSL 仍可维护 | `final-target-red.log` → `final-target-green.log`；`targets.test.tsx` |
| 来源/日期标签混用 | 英/中四例 RED：来源占位符误为目标/模板，日期控件误为补数日期范围错误。独立翻译键与真实组件选择测试 GREEN；无效 JSON 的旧草稿保留边界不变 | `final-ui-red.log` → `final-ui-green3.log`；`mapping.test.tsx` |
| 测试修正记录 | 首次 GREEN 因新增中文翻译缺引号导致未能收集；修正语法。第二次四例失败为 AntD Cascader 占位符是 span、MDY 同时有隐藏与可见选项；改为真实文本和可见选项定位，没有弱化业务断言 | `final-ui-green.log`、`final-ui-green2.log` 保留失败历史 |
| 真实目标编辑 | 四个位置字段禁用，凭据可编辑；真实 PUT 更改库名返回 409，列出 Browser fields / Browser SQL 两条规则，位置与 revision 不变。留空已存口令可通过真实全部检查并保存，revision 变为 2 | `temp/result-sync-db/screens/27-01-referenced-target.png` |
| 真实日期/映射 | 当前文件在新 Vite 5176 验证：中文“选择字段来源”“日期格式顺序”和英文“Choose a source”“Date format order”；vendor.name 映射与预览 ACME。MDY 对 15/03/2567 显示月份错误，改回 DMY 预览 2024-03-15。GET 原规则仍为 DMY、无 vendor 映射，证明未保存草稿 | `screens/27-02-date-format-zh.png`、`27-03-date-format-en-invalid.png`、`27-04-mapping-date-preview.png` |

旧 Vite 5175 在 reload 后仍返回缓存的旧日期标签转换模块；确认实际资源仍含 `sync.dateOrder` 后，启动会话自己的新 Vite 5176，不改生产代码掩盖缓存。新页面控制台无 error/warn。真实 API 与新 Vite 在最终后端全量前已停止，同步进程此前已停止；后端全量期间不并行操作共享测试库或运行 CPU 密集的前端测试/构建。

### AC → 测试 → 结果

下表“本地”指已有单元/真实 PostgreSQL 集成或真实浏览器证据，不代表 Compose 环境验收。最终后端重跑 2049 / 2049 通过，覆盖下列全部后端用例；首次全量的耗时失败如实保留。测试文件位于 `services/api/tests/integration/`（I）、`services/api/tests/unit/sync/`（U）、`apps/web-admin/src/pages/sync/`（UI）；函数名是可检索的精确测试名。

| AC | 覆盖测试 / 真实操作 | 结果与未覆盖说明 |
|---|---|---|
| AC-FR-ENTRY-010-01 | I `test_sync_db_roles.py::test_writer_cannot_connect_business_db`、`test_writer_cannot_create_table`；实际 psql 模板执行 | 本地已验证；默认命名库的 Compose/db-roles 初始化和密码认证仍阻塞 |
| AC-FR-ENTRY-010-02 | I `test_sync_api_targets.py::test_add_default_target_flow`；浏览器 26-01/02 | 本地与真实 UI 已验证；浏览器使用隔离的测试库名/账号，默认部署库未初始化 |
| AC-FR-ENTRY-010-03 | I `test_sync_worker.py::test_two_targets_each_written` | 两个真实目标库均写入；Compose 多库走查仍未执行 |
| AC-FR-ENTRY-010-04 | I `test_sync_targets.py::test_rejected_configs_leave_saved_row_unchanged`、`test_privilege_rejection`；UI targets | 本地拒绝/保留配置已验证；业务 CONNECT 探测网络失败必须拒绝而非假定无权限 |
| AC-FR-ENTRY-010-05 | I `test_sync_worker.py::test_master_switch_off_keeps_pending`；U runtime / worker loop | 本地暂停保留已验证；生产进程恢复与一轮生效时间仍需 Compose 走查 |
| AC-FR-ENTRY-010-06 | I `test_sync_api_targets.py::test_runtime_validation_422`；U `test_runtime.py::test_statement_timeout_above_job_timeout_rejected`；UI runtime | 本地与 UI 已验证 |
| AC-FR-ENTRY-010-07 | I `test_sync_api_rules.py::test_create_two_step_rule_version_1`；UI wizard；浏览器 26-03/05 | 本地与真实 UI 已验证 |
| AC-FR-ENTRY-010-08 | I `test_sync_api_targets.py::test_every_sync_endpoint_requires_admin`、`test_target_write_requires_csrf`；U admin routes | OpenAPI 全部同步接口逐项普通组织 owner 401、CSRF 已验证 |
| AC-FR-ENTRY-010-09 | I `test_sync_api_rules.py::test_concurrent_edit_conflict_and_worker_uses_version_2` | 本地 409 与真实 worker 版本 2 已验证 |
| AC-FR-ENTRY-010-10 | I `test_sync_worker.py::test_disabled_target_keeps_pending_then_writes`；I `test_sync_api_targets.py::test_disable_enable_and_delete_in_use_409` | 本地已验证；真实 Compose 停用/恢复走查未执行 |
| AC-FR-ENTRY-010-11 | I `test_sync_api_targets.py::test_referenced_target_location_cannot_redirect_cleanup`、`test_unused_target_location_remains_editable`；UI targets；浏览器 27-01 | 最终定向 37 项与 UI 全量 GREEN，真实 409/凭据维护已验证 |
| AC-FR-ENTRY-011-01 | I `test_sync_registration.py::test_level0_confirm_registers_one_event`；I `test_sync_worker.py::test_confirm_writes_within_one_pass`、`test_real_notification_wakes_worker_before_poll`；浏览器 26-05 | 正式确认与真实写入已验证；生产 Compose 10 秒 SLA 仍未测量 |
| AC-FR-ENTRY-011-02 | I `test_sync_registration.py::test_level2_registers_only_after_final_approval` | 本地真实确认/复核服务已验证；浏览器两级复核未走查 |
| AC-FR-ENTRY-011-03 | I `test_sync_registration.py::test_paused_registered_disabled_not`；I `test_sync_retry.py::test_paused_rule_resumes_and_disabled_registers_nothing` | 本地已验证 |
| AC-FR-ENTRY-011-04 | I `test_sync_registration.py::test_generic_result_not_registered` | 本地已验证 |
| AC-FR-ENTRY-011-05 | I `test_sync_worker.py::test_reconfirm_replaces_lines` | 本地当前状态重做与无多余明细已验证；完整真实重新识别流程未走查 |
| AC-FR-ENTRY-011-06 | I `test_sync_registration.py::test_delete_results_registers_revoke_only_if_synced`；I `test_sync_worker.py::test_delete_results_revokes` | 本地 DELETE/KEEP 已验证；Compose 撤销 10 秒时限未测 |
| AC-FR-ENTRY-011-07 | I `test_sync_retry.py::test_unavailable_target_retries_others_succeed`；确认回滚边界测试 | 本地一库故障不阻断另一库已验证；真实容器停止/恢复尚未执行 |
| AC-FR-ENTRY-011-08 | I `test_sync_retry.py::test_retries_exhausted_marks_failed`；U `test_runtime.py::test_retry_delay_doubles_and_caps` | 本地九次失败终态与退避已验证；无需等待生产实时时长 |
| AC-FR-ENTRY-011-09 | I `test_sync_api_events.py::test_query_failed_by_rule_and_pagination`；UI events | 本地与 UI 已验证；历史错误不含原始载荷，原值检查仅通过显式样例预览 |
| AC-FR-ENTRY-011-10 | I `test_sync_api_events.py::test_delete_by_filter_300`、`test_delete_preview_expands_whole_job_rule_pair`；UI events；浏览器 26-08/09 | 300 个真实任务与目标行、删除 audit 已验证；浏览器真实案例为一个任务 |
| AC-FR-ENTRY-011-11 | I `test_sync_api_events.py::test_delete_with_retrying_409_retains_all`、`test_delete_rechecks_confirmation_registered_between_locks`；UI events | 本地并发与 UI busy 409 已验证 |
| AC-FR-ENTRY-011-12 | I `test_sync_api_events.py::test_purge_failure_visible_and_retryable`、`test_failed_purge_manual_retry_clears_barrier`；UI events | 本地恢复/新 ID 重试已验证；错误查找或离线绝不判为成功；真实停容器后恢复未走查 |
| AC-FR-ENTRY-011-13 | I `test_sync_api_dry_run.py::test_dry_run_two_steps_rolls_back`；UI events；浏览器 26-04/07 | 实际数据库 1/2 行回滚、无事件已验证 |
| AC-FR-ENTRY-011-14 | I `test_sync_api_dry_run.py::test_dry_run_shows_constraint_error`；UI events | 本地数据库约束与 UI 定位已验证 |
| AC-FR-ENTRY-011-15 | I `test_sync_api_events.py::test_retry_failed_record_keeps_original`；UI events | 本地新事件处理成功、旧失败保留及 audit 已验证 |
| AC-FR-ENTRY-011-16 | I `test_sync_api_events.py::test_backfill_limits_and_bangkok_dates`；UI rules | 40 个真实任务与曼谷日期/天数/数量上限已验证；真实 UI→worker 补数未走查 |
| AC-FR-ENTRY-011-17 | I `test_sync_api_events.py::test_delete_then_backfill_restores`；浏览器 26-09 | 本地删除后补数重建已验证；真实浏览器证明业务结果/版本保留 |
| AC-FR-ENTRY-012-01 | I `test_sync_registration.py::test_load_context_uses_confirmed_template_version`；U sources/views | 确认版本与系统变量本地已验证 |
| AC-FR-ENTRY-012-02 | I `test_sync_executor.py::test_header_and_lines_written`；U render；浏览器 26-05 | 实际 1 表头/2 非空明细已验证 |
| AC-FR-ENTRY-012-03 | I `test_sync_executor.py::test_second_step_failure_rolls_back` | 实际第二步失败整体回滚已验证 |
| AC-FR-ENTRY-012-04 | U `test_render.py::test_document_row_with_concat`；I executor | 本地拼接与身份关联已验证 |
| AC-FR-ENTRY-012-05 | I `test_sync_api_rules.py::test_invalid_mapping_422_rule_unchanged_and_validation_200`；U validate | 本地字段/关联列拒绝已验证 |
| AC-FR-ENTRY-012-06 | U `test_examples.py::test_auto_match_leaves_unmatched_unmapped_and_preserves_edits`；UI mapping | 本地/UI 自动匹配只修改草稿已验证 |
| AC-FR-ENTRY-012-07 | I `test_sync_executor.py::test_upsert_keeps_downstream_column`、`test_upsert_lines_deletes_extra_rows` | 本地 UPSERT 保留下游列、删除多余明细已验证 |
| AC-FR-ENTRY-012-08 | U `test_values.py::test_amount_thai_date_and_map`；浏览器 26-04/05、27-04 | 数值/泰历/字典本地已验证；真实日期与数值已验证 |
| AC-FR-ENTRY-012-09 | U `test_render.py::test_on_error_fail_reports_step_column_row_raw`、`test_on_error_null_writes_none`；I executor | 本地转换失败与 NULL 策略已验证；历史 DTO 不保存原始载荷，样例预览可看原值 |
| AC-FR-ENTRY-012-10 | U `test_sqlmode.py::test_forbidden_statements`、`test_foreign_catalog_and_quoted_schema_are_checked` | 本地 SQL 禁止语句/跨 schema 已验证 |
| AC-FR-ENTRY-012-11 | I `test_sync_executor.py::test_sql_param_injection_saved_verbatim`；U sqlmode | 真实参数注入文本原样保存、表仍存在已验证 |
| AC-FR-ENTRY-012-12 | I `test_sync_executor.py::test_sql_detail_view`；浏览器 26-06/07 | 实际类型化明细视图/数量转换已验证 |
| AC-FR-ENTRY-012-13 | I `test_sync_executor.py::test_sql_header_view_and_no_src_objects_left`；浏览器 26-07 | 实际泰历/大写与无持久 src 对象已验证 |
| AC-FR-ENTRY-012-14 | I `test_sync_api_rules.py::test_header_lines_preset_and_sql_example_api`；UI wizard；浏览器 26-03 | 本地与真实 UI 两步预设已验证 |
| AC-FR-ENTRY-012-15 | I `test_sync_api_rules.py::test_preview_shows_raw_value_and_error_without_target_connection`；UI mapping；浏览器 26-04、27-04 | 原值/数值预览/失败原因已验证；离线预览不连接目标库 |
| AC-FR-ENTRY-012-16 | I `test_sync_api_dry_run.py::test_example_sql_dry_run_succeeds`；UI sql；浏览器 26-06/07 | 真实 SQL 示例/校验/试运行已验证 |
| AC-FR-ENTRY-012-17 | I `test_sync_api_rules.py::test_ddl_suggestion_creates_nothing`；UI wizard | 本地可复制建表建议、无执行已验证 |
| AC-FR-ENTRY-012-18 | U `test_validate.py::test_upsert_without_unique_gives_alter_fix`；I `test_sync_api_rules.py::test_upsert_without_unique_422_fix`；UI mapping | 本地/UI 422 与 DBA 建议已验证 |

### 平台备份 AC → 脚本证据 → 未满足验收

| AC | 已运行的脚本证据 | 结果与未覆盖说明 |
|---|---|---|
| AC-FR-PLAT-006-01 | `scripts/tests/backup.test.sh`：三个库分别生成 dump/上传；一个库失败不阻止其余两个 | fake 回归通过；未实际执行每日调度、pg_dump 或备份桶上传，30 天桶生命周期也未核验 |
| AC-FR-PLAT-006-02 | `scripts/tests/backup.test.sh`：8 天前本地文件删除、6 天前文件保留 | 本地文件保留逻辑通过；生产调度与目录权限未核验 |
| AC-FR-PLAT-006-03 | `scripts/tests/backup.test.sh`：上传失败退出 1、保留本地 dump 并记录失败 | fake 上传失败路径通过；未对真实对象存储制造失败或验证上传 |
| AC-FR-PLAT-006-04 | `scripts/tests/restore-check.test.sh`：业务备份保留 ACL、恢复前建立报表账号、检查迁移版本 | fake 命令顺序回归通过；没有实际恢复业务数据库，不宣称可用数据库恢复成功 |
| AC-FR-PLAT-006-05 | `scripts/tests/restore-check.test.sh`：两个同步库与自定义库名、一个恢复失败不阻止其他检查 | fake 回归通过；未实际 pg_restore 或读取恢复后的表/数据，仍为 Task 27 门禁 |

### 审查、裁决与未满足门禁

作者自查覆盖计划 Review Focus：旧模板字段缺失、DBA 变更表、泰文/SQL 特殊字符、确认后立即删除、空明细；对应 render/executor/sqlmode/worker 回归均存在。另核对目标提交早于业务状态提交、write_intents 崩溃后清理、PURGE 屏障、精确新 ID 查询、凭据脱敏和管理员/CSRF 边界。自查不替代独立审查。

全部实施裁决按发生顺序保留于本计划专属 `.superpowers/sdd/plan/progress.md` 的 `Ruling:` 行，含原因与代价；未提交前保留该 ledger，不删除或把 base=head 伪称为已提交任务。没有登记 `minor (deferred)` 项；上述既有 Hook / 大 chunk 警告如实保留，不进行无关报表改动。

- **既有耗时用例不稳定**：`test_password_check_does_not_block_event_loop` 在三次全量中两次超限（343 ms、329 ms），一次通过；认证代码仍用 `asyncio.to_thread`，300 ms 门槛未改，根因未定位，CI 中可能偶发失败。
- **Task 27 仍未完成**：Docker 不可用，未验证 Linux Compose 启停、默认同步库/角色实际初始化、密码认证隔离、容器停止/恢复、全库真实备份和恢复。fake 脚本、Python fixture 镜像、Windows 原生 API/worker 均不能替代这些证据。
- **shellcheck 未运行**：本机命令不可用；不能以脚本测试退出 0 代替。
- **独立审查未完成**：工具明确禁止 general-purpose reviewer，未尝试替代渠道；作者同源盲点仍在，当前不宣称 merge-ready。
- **发布授权未取得**：未暂存/提交、推送、部署、合并或归档。需求索引指向活跃 delta，只有授权归档后才能切换到尚不存在的主规格；未触碰预先存在的 `docs/10-product/User-Manual.md`。

