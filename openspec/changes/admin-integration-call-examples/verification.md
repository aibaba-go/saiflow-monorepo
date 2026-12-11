# 后台 ID 展示与调用示例验证记录

## 范围与授权

- 负责人已确认实施方案，并授权仅提交本次变更、推送 develop 和通过 Actions 部署 TEST；不部署生产，不归档前置 result-sync 变更。
- FR-SYS-064：组织列表真实 tenant_id，保留 member_count、搜索、每页 50 条分页与详情链接。
- FR-ENTRY-028：应用内部 id 独立展示，appid 与既有管理操作不变。
- FR-ENTRY-029：当前凭据和完整授权对的可复制 POST 文本；保留必填 tenantId，不查询、不写入、不持久化凭据。
- 前端改动，无后端、接口、迁移、生成客户端、依赖或部署配置改动。已有无关部署脚本、产品文档和 sync-query-api 验证记录不进入本次提交。

## TDD 与本地结果（2026-12-06）

命令通过固定 pnpm 12.11.2 执行：`npm exec --yes --cache ./temp/npm-cache --package=pnpm@12.11.2 -- pnpm ...`。日志位于 `temp/admin-integration-call-examples-20261206/`。

| 需求/AC | 用例与边界 | RED | GREEN |
|---|---|---|---|
| FR-SYS-064 AC-04/05 | 两种语言、9/3 与 12/0、搜索清除、51 条翻页和真实详情链接；原管理用例保留 | 新增 3 项缺少 ID 列失败，原 8 项通过 | organizations.test.tsx 11/11 |
| FR-ENTRY-028 AC-01 | 内部 ID 2、完整认证凭据、两种语言、日志链接和既有编辑/轮换/状态 | 新增 2 项缺少 ID 列失败，原 10 项通过 | 应用 ID 阶段 12/12 |
| FR-ENTRY-029 AC-01/02 | POST/Header/JSON、page=1/pageSize=100、(9,7)/(12,7)/(12,8) 整体选择 | 新增弹窗用例因按钮缺失失败 | integration-apps.test.tsx 23/23 |
| FR-ENTRY-029 AC-03/04 | 加载/空授权/503/显式重试、复制成功/失败、无查询/写入 | 弹窗阶段 11 项预期失败、原 12 项通过 | 同上 |
| FR-ENTRY-029 AC-05 | 重开获取轮换后密钥、迟到 A 不覆盖 B、中文和特殊字符、安全文本渲染、无持久化 | 同上 | 同上；通用文档回归 9/9 |

第一次弹窗 GREEN 有一项测试把既有中文“暂不可用”写成“暂时不可用”；核对实际资源后修正测试预期，不改原错误文案。

- 相关三文件回归：43/43，通过。
- `pnpm -r test`：103 文件、1227 测试全部通过（api-client 5、ui 210、line-mini 447、web-admin 219、web-pc 346）。
- `pnpm -r lint` 与 `pnpm -r build`：退出码 0，三应用生产构建通过。
- `openspec validate admin-integration-call-examples --strict`：通过。
- `git diff --check` 与 `bash scripts/check-no-secrets.sh`：通过。
- 现有 jsdom 伪元素 getComputedStyle 提示、生产 bundle 大小警告仍存在；未为消除它们修改无关代码。
- 后端管理员隔离、no-store 和无密钥审计沿用 `test_list_and_detail_show_full_secret_no_store_and_audit_view`、`test_user_session_or_owner_gets_401`；本轮本地未运行需 PostgreSQL 的后端套件，交由 Actions 全量门禁验证。

## 浏览器交互检查

启动真实 Vite 管理端，访问本地 `/sync/apps`；仅在 HTTP 边界提供合成应用、组织、授权和密钥，未读取或修改客户数据。

- 真实 React 页面显示内部 ID 2；弹窗使用当前详情密钥，不采用旧列表密钥；请求正文为所选 ruleCode/字符串 tenantId、page=1、pageSize=100。
- 三个可辨识授权对；选 Somchai/12/Invoices 后正文为 tenantId=12、ruleCode=R_INVOICEA，Header 仍使用当前应用。
- 复制边界受控替身收到完整当前文本，成功提示可见；受控拒绝出现中文失败提示。没有测试操作系统实际剪贴板权限。
- 关闭重开读取新密钥；空授权无请求，503 无请求/密钥且可重试，等待状态无请求/密钥。
- 中文标题、请求标签、警示正常；含 script 字样的合成密钥只作为文本，没有 script DOM。
- 690×722 结构测量中 pre 的 clientWidth 与 scrollWidth 均为 626，长密钥换行；组织显示 9/3、12/0，搜索 siam 和清除正确。
- 全程记录的管理请求均 GET，无查询端点或写请求；localStorage 仅语言，sessionStorage 无密钥；浏览器无 error/warn 控制台消息。
- **视觉限制**：内置浏览器 surface 为 hidden，原生点击/截图不可用。使用页面 DOM 事件完成上述交互检查；没有成功截图，也没有完成可见窗口下的视觉/窄屏验收。该检查不能替代 TEST 管理员业务验收。

## 最终审查

- 独立 general-purpose 审查代理被 disallowedTools 配置禁用；未改用其他入口绕过，独立审查未完成。
- 作者进行了单独只读自审，核对完整前端 diff、新弹窗、delta specs 和五项 Review Focus。未发现 Critical/Important 阻断项；没有延后处理的具体 Minor 发现。
- 确认查询键按 appId 隔离、组件按 ID 重建、staleTime=0/gcTime=0/retry=false、读取期间隐藏请求、授权整体选择、React 文本渲染，通用凭据占位文档未改。自审不等同于独立审查。

## 执行裁定

- 按明确的 develop-only 指示在现有工作区实现，不另建分支/工作树；代价是提交前必须逐文件检查与选择性暂存，以免混入既有工作。
- 临时记录和日志用 temp，不用框架 .superpowers 临时目录，遵守仓库隔离规则。
- pnpm 不在 PATH，使用固定版本 npm exec；没有安装新项目依赖或改 lockfile。

## TEST 交付

待本次确切提交完成 CI 后自动发布；当前不声称已部署。环境 host 已从 GitHub test 环境变量读取：

- 管理端：https://dev-saiflow-admin.aibaba.asia
- PC：https://dev-saiflow-app.aibaba.asia
- LINE：https://dev-saiflow-line.aibaba.asia

发布后核对三站 HTML、`/api/v1/health` 的 status/database/version、两个查询副本与管理员入口；结果追加于本记录。真实 TEST 登录后的三项功能、实际剪贴板与可见视觉验收由负责人执行，健康通过不代表业务验收完成。
