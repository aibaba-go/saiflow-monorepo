# Web 套餐到期提示验证

日期：2026-12-03。基线：`29c0e84f690204960371fbdb611d3181f3460d32`。工作分支：`feat/billing-library-followup`。

## TDD 与验收

- RED：`billing.test.tsx` 新到期提醒断言失败，4 failed / 7 passed；失败因缺少提醒及重复日期，非到期控制组通过。
- GREEN：同一文件 11 passed。
- AC-FR-SYS-102-05：en/th/zh 参数化覆盖 Starter、免费额度 77、单一 `2026-11-30`、隐藏免费日期 `2026-12-13`；UTC 11/29 18:00 转为曼谷 11/30。首页对照保留免费日期。
- AC-FR-SYS-102-06：有效套餐及从未开通控制组没有提醒，原日期保留。
- AC-FR-SYS-102-07：到期 Kinder 保留余量与暂停状态。
- 不改账务 API、资格判断、套餐目录或 LINE Mini 生产代码。仅 PlansPage 启用共用卡的新选项。

命令使用锁定的 `pnpm@12.11.2`，在隔离工作树执行：

- `pnpm --filter @saiflow/web-pc test src/pages/billing.test.tsx`：11 passed。
- 最终 `pnpm -r lint && pnpm -r test && pnpm -r build`：退出 0；前端总计 1159 passed（api-client 5、ui 210、LINE Mini 447、web-admin 151、Web PC 346）。其中包含本次独立的单据库删除变更。
- lint 无错误，保留三个既有 `react-hooks/exhaustive-deps` 警告，位于 LINE ReportDetailPage、Web ReportDesignPage、Web ReportViewPage；未做无关清理。Vite 既有构建提示不改变成功退出结果。
- 完整日志在仓库根 `temp/billing-library-frontend-{lint,full,build}.log`，不作为正式资产提交。

## 浏览器

启动真实 Vite 开发服务 `127.0.0.1:5297`，在浏览器中用本地请求夹具验证页面；未改 TEST 数据或服务鉴权。

- 英、泰、中三语实际提醒都包含 Starter 和单一曼谷日期，免费 77 保留，免费日期隐藏。
- 实际切换首页和套餐页核对有效套餐、从未开通与到期暂停 Kinder；Kinder 提醒保留 77 与 paused，日期只出现一次。
- 首页对照仍显示免费额度日期，不新增到期 Alert。
- 690×722 视口检查页面结构；用量卡宽 520、提醒宽约 479。既有 `.pc-shell` 最小宽度 1200 导致横向滚动，不宣称页面已适配移动宽度。
- 截图工具返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`（原生视图不可见）；完成 DOM 与交互检查，但未完成截图或人工视觉验收。早期本地夹具遗漏 Dashboard progress、价格误用数字导致的失败已修正夹具，未给生产代码加无关兜底。

## 自审与实施裁决

独立 reviewer 调用被本会话工具配置禁用，没有换用其他代理或通道。按 reviewer 模板完整自审：重点核对 opt-in 范围、日期分支、三语、余量及暂停、首页和 LINE 不变；未发现 Critical / Important 问题。作者自审弱于独立审查，不能替代负责人验收。

Ruling：保留既有 Web PC 1200 最小宽度，不扩展为响应式改造——本需求只更改到期卡；若这一边界不符合期待，窄视口仍需横向滚动。

## 发布边界

按负责人授权，仅通过 Deploy Actions 发布 TEST；不归档、不合并默认分支、不部署生产。健康检查之后交负责人做功能验收。自动抽取故障独立未结论，本变更不宣称修复该问题。

## TEST 发布结果

- 功能提交：`e415377ca53542014ad33e96bada7911e5b2b79d`；与单据库删除分别提交，最终发布 SHA `91fce7c23a8eaff1e731cd1ca38d4f4658d233a7`。
- [CI 47114376668](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47114376668)：同 SHA 五项门禁全部成功，后端 2071、前端 1159，契约一致性及隔离备份恢复通过。
- [Deploy 47116268983](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47116268983)：同 SHA 的 TEST 部署一次成功；迁移 0026→0027、两份数据库备份与三站健康通过。
- 部署后独立用已安装 Python 解释器运行 smoke-check，三站均 HTTP 200 text/html、status/database=ok、版本精确匹配。首次本机默认 python3 调用未能校验 JSON，改用脚本支持的 PYTHON 配置后通过，未修改服务或部署脚本。
- 真实 TEST 浏览器打开套餐页到登录页，无本地请求夹具；登录后的功能验收交负责人，不声明完成真实帐号验收。
- 功能与发布分支均已推送，develop 保持原状；工作树保留。此节为发布后追加的本地证据，未再创建影响部署 SHA 的提交。
