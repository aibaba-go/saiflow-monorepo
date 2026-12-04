# 单据库删除未确认记录验证

日期：2026-12-03。基线：`29c0e84f690204960371fbdb611d3181f3460d32`。分支：`feat/billing-library-followup`。

## TDD 与 AC

后端先新增删除、历史、授权、并发与迁移测试，观察新端点返回 405 / 资格位缺失等预期失败，再实现。前端先观察缺少删除入口的失败；初期未注册夹具等待错误标题的失败单独修正，不能算功能 RED。翻页回归在空关键词延迟回调重置页码时失败，增加不变关键词守卫后通过。

| 验收 | 实际证据 |
| --- | --- |
| AC-FR-OCR-017-06 | `test_delete_unconfirmed_keeps_file_usage_and_audit`：204、列表/首页/报表视图排除、任务/result/changes/template-options 404；保存/确认/重识别/取消/模板切换/重复删除及幂等回放不能复活；原件、结果、原始载荷、用量、占用保留，无同步事件，仅一条删除审计。上传者原件仍 200，非上传者不能凭移除任务取得访问。 |
| AC-FR-OCR-017-07 | 同租户不可见及跨租户 404、可见但无核验权限及游客 403；本人核验与核验他人权限分别允许。 |
| AC-FR-OCR-017-08 | 识别中、失败、待复核、已确认、模板匹配中 409；真实确认→复核退回及再删除结果后仍不可移除；既有删除结果测试保留。 |
| AC-FR-OCR-017-09 | 独立鉴权请求、独立数据库会话和任务行锁，强制两种获胜顺序：先确认 200 / 删除 409；先删除 204 / 确认 404；没有双成功或额外同步。观察锁等待使用当前数据库和清除统计快照，避免统计缓存导致错误屏障。 |
| 迁移 | 0026→0027 保持 reporting.jobs 列与 reporter 权限；隐藏标记行但保留物理行；无标记可降级，有标记拒绝降级复活。 |
| AC-FR-SYS-130-04 | `confirms a named library deletion and refreshes to-verify`：文件名、保留说明、取消无请求、重复点击一请求、成功提示、单据库/待核验及对应缓存更新；首页无删除。 |
| AC-FR-SYS-130-05 | 资格和核验权限组合、未注册引导、历史/已确认/无核验他人权限无入口；仅 Library 传入回调，LINE Mini 无生产入口。 |
| AC-FR-SYS-130-06 | 409 刷新为已确认并保留记录；普通 403 保留记录与弹窗、不误报成功；三语、删除末页回到有效页并保留筛选、租户切换后旧请求仅影响旧租户缓存。 |

## 完整命令与结果

Python 命令在隔离工作树 `services/api` 内，以已有虚拟环境执行等价的锁定工具模块；测试专用本地 PostgreSQL 18，`127.0.0.1:55439/saiflow_test_billing_library`，`REQUIRE_INTEGRATION=1`，不是部署数据库。

- `python -m pytest tests/integration/test_ocr_jobs.py tests/integration/test_review_confirm.py tests/integration/test_dashboard.py tests/integration/test_migrations.py -q`：此前目标 37 passed；随后增加匹配中、真实退回及隐藏入口断言，包含于下方完整运行。
- 最终 `python -m ruff format . && python -m ruff check . && python -m ruff format --check . && python -m pytest -q`：退出 0，411 文件格式检查通过，2071 passed in 933.61s，无 skipped 或失败。
- `pnpm --filter @saiflow/web-pc test src/pages/ocr-library.test.tsx`：20 passed。
- 最终锁定 `pnpm@12.11.2` 的 `pnpm -r lint && pnpm -r test && pnpm -r build`：退出 0；1159 passed（5 / 210 / 447 / 151 / 346）；无 lint 错误，三个既有报表 Hook 警告保留。
- OpenAPI 和 TypeScript 契约由实际导出器及生成器生成，没有手写契约；最终契约一致性另外由 CI 门禁执行。
- 日志：仓库根 `temp/billing-library-backend-full.log`、`temp/billing-library-frontend-{lint,full,build}.log`，不提交临时日志。

## 浏览器证据与限制

真实 Vite `127.0.0.1:5297`，仅本地浏览器请求夹具，21 条 Browser 文件；未删除 TEST 真实记录。

- 点击行内删除停留单据库，确认框含原件名和保留说明；取消零请求、21 条保持。
- 第 2 页第 21 条确认删除，实际仅一条 DELETE；自动回第 1 页，剩余 20 条，成功提示出现。
- 状态冲突 409：保留 Browser-1，刷新为 Confirmed/View detail，无删除按钮，弹窗关闭并显示状态变更错误。
- 普通 403：Browser-2 及弹窗保留，显示权限错误。首页对照无新增删除。
- 690×722 视口确认弹窗宽 520，结构可检查；既有 Web PC 最小宽 1200 仍需横向滚动，不扩展响应式改造。
- 待核验队列刷新、挂起请求重复提交、租户切换和 th/zh 弹窗由 RTL 自动化覆盖，未逐一完成额外浏览器检查。
- 原生截图返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`；已检查 DOM/交互，不宣称完成截图视觉验收。

## 完整自审与裁决

独立审查代理被配置禁用，没有换身份、工具或通道重试。作者按 reviewer 模板完整自审，重点核对共同可见条件、锁后刷新 ORM 行、独立复核入口、事务内审计、原件访问及占用、视图权限和拒绝复活、原租户缓存、请求期间按钮锁定。未发现 Critical / Important 问题；作者自审弱于独立审查，功能仍交负责人验收。

- Ruling：临时 ledger 放仓库根 temp JSON，保留旧工作树未提交成果并另建本次隔离树——符合仓库临时隔离要求，代价是临时记录不随提交保留。
- Ruling：生成契约使资格位在 TS 必填，给两个 LINE 测试 JobOut 夹具补 false，不改 LINE 生产代码——保持真实契约与完整构建，若遗漏夹具仍会由类型检查拦截。
- Ruling：分页空关键词守卫和末页有效页校正随本功能提交——删除末页与现有翻页回归必须稳定，代价是该提交包含紧邻分页修正。
- Ruling：独立代理禁用后完整自审且披露限制，不绕过工具权限——代价是没有第二位审查者。
- Ruling：保留既有 1200px 布局而不追加移动改造——代价是窄视口仍需横向滚动。

## 发布与恢复边界

仅按授权经同一最终 SHA 的 Actions CI、Deploy 发布 TEST。保留部署前业务与同步数据库备份并核对 CI 恢复演练；不对真实记录代为删除，不部署生产，不归档或合并默认分支。

一旦有移除标记，不能直接换旧镜像或降级 schema 作为默认回滚，否则会重新展示移除记录；优先前向修复。恢复备份须另评估数据边界并取得授权。健康通过不等于负责人功能验收通过。

自动抽取问题独立未解决：TEST 管理运行时接口需要有效管理员会话，现有访问返回 401，没有取得问题任务的确认、事件、worker 运行时与错误时间线；不推断五秒轮询故障，不用补数或认证绕过掩盖。

## TEST 发布结果

- 删除提交及最终部署 SHA：`91fce7c23a8eaff1e731cd1ca38d4f4658d233a7`；前一个独立提交 `e415377` 为套餐提醒。
- [CI 47114376668](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47114376668)：同 SHA 所有门禁成功，后端真实 PostgreSQL 2071 passed in 586.02s、前端 1159、脚本、契约一致性、Compose 健康及隔离恢复演练通过。
- [Deploy 47116268983](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47116268983)：同 SHA、environment=test，一次成功；正式执行迁移 0026→0027。
- 迁移前同一时点 `20261203T133309Z` 两份非空备份：业务库 `saiflow-20261203T133309Z.dump` 287047 bytes，同步库 `saiflow_sync-20261203T133309Z.dump` 9310 bytes，均上传 `gs://saiflow-db-backup/test/`。本次没有在 TEST 额外恢复这两份 dump，恢复证据来自同 SHA 的隔离 CI 演练。
- 三站独立 smoke-check：HTTP 200 text/html，health status/database=ok，version 精确匹配最终 SHA。外部 5432 关闭由 Deploy 核验；本机 smoke 首次默认 python3 未成功解析 JSON，改用既有虚拟环境 PYTHON 后通过，未改部署脚本。
- 同步容器在发布日志中 Started；这仅证明启动步骤执行，不证明问题任务已抽取。真实 TEST 浏览器无本地夹具，管理运行时 GET 仍 401；未对真实记录删除或补数，自动抽取排查仍待有效管理员上下文及问题任务时间线。
- 保留工作树与两个功能提交，feature/release 分支已推送；develop 仍为 29c0e84，不扩展合并范围。此节为发布后追加的本地证据，未再提交或更换部署 SHA。
- 日志存仓库根 temp 下 `billing-library-ci-full.log`、`billing-library-deploy-full.log`。健康通过后交负责人核验：到期卡单一日期、可删除从未确认记录、待核验同步消失、曾提交/退回不可删除。
