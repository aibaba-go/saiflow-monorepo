# sync-query-api 验证记录

- 日期：2026-12-05；2026-12-06 账号复用修订见 §8。
- 范围：FR-ENTRY-016–027，42 条 AC；依据 [spec](specs/result-sync/spec.md)、[proposal](proposal.md)、[plan](plan.md)。
- 执行方式：Native，主会话实现。分支 `develop`，基线 `f6de4dc3277d378bf09fdbdeb95a25bf6c517056`；实现提交 `67e6f44`、`4935065`，TEST 部署提交 `fdda9a0`（见 §7）。
- 状态：2026-12-06 账号复用修订的后端全量 2283 项、前端 1211 项通过，提交 `722e1bf` 已部署 TEST，三个站点版本核对一致（§8）。**此前 TEST 查询服务不可用，缺少查询账号口令是尚未直接确认的推断；独立审查、可见浏览器截图/视觉验收、TEST Caddy 故障切换、用户功能验收仍未完成，不宣称交付验收全部通过。**
- 未执行归档或生产操作；未修改无关产品手册草稿。

## 1. 环境与实际命令

后端测试使用仓库 `temp/sync-query-api/pgdata` 下新建的本地 PostgreSQL：`127.0.0.1:26435/saiflow_test_sync_query`，不连接远程或共享数据库。所有 Python 命令的工作目录均为 `services/api/`。

| 验证 | 命令/方式 | 实际结果 | 日志 |
|---|---|---|---|
| 后端全量 | `bash ../../temp/sync-query-api/pytest.sh -q`；wrapper 设置 `TEST_DB_*`、`REQUIRE_INTEGRATION=1`、临时目录及缓存隔离 | **2279 passed in 1010.76s**，0 失败、0 跳过 | [backend-final-suite.log](../../../temp/sync-query-api/backend-final-suite.log) |
| 后端规范 | `.venv/Scripts/python.exe -m ruff check .`；`ruff format --check .` | All checks passed；448 files already formatted | [backend-final-lint.log](../../../temp/sync-query-api/backend-final-lint.log) |
| 管理端 | `pnpm --filter @saiflow/web-admin test && pnpm --filter @saiflow/web-admin lint && pnpm --filter @saiflow/web-admin build` | 28 文件、201 测试通过；eslint、TypeScript、Vite 构建通过 | [frontend-task18-green.log](../../../temp/sync-query-api/frontend-task18-green.log) |
| 全前端仓库 | `pnpm -r lint && pnpm -r test && pnpm -r build` | 1209 测试通过：api-client 5、ui 210、line-mini 447、web-admin 201、web-pc 346；lint/build 退出码 0 | [workspace-final.log](../../../temp/sync-query-api/workspace-final.log) |
| 实际接口生成 | `pnpm generate:api-client`；前后 SHA-256 比对两个 OpenAPI 文件及生成的 schema | 三个文件内容完全相同，生成幂等；客户端由实际后端 OpenAPI 生成 | [generation-final.log](../../../temp/sync-query-api/generation-final.log) |
| 部署行为 | 本地 Caddy `adapt`、解析 Compose、实际 psql 角色权限；执行 `scripts/tests/query-deploy.test.py` | 4 tests，OK；不是 Docker 部署或在线故障切换 | [deploy-final.log](../../../temp/sync-query-api/deploy-final.log) |
| OpenSpec | `openspec validate sync-query-api --strict` | Change 'sync-query-api' is valid | 会话命令结果 |
| 空白与范围 | `git diff --check`；`git status --short` | 空白校验通过；无关草稿仍未跟踪，未纳入本次改动 | 会话命令结果 |

命令使用仓库声明的 `pnpm@12.11.2`，通过 npm exec 启动；npm/uv 缓存均放在 `temp/sync-query-api/`。全仓 lint 保留既有 line-mini/web-pc 的 3 条 hook dependency 警告；测试输出有 jsdom 的 `getComputedStyle` 伪元素未实现诊断，构建有 chunk size 警告，不把退出码 0 描述为“零警告”。

临时日志不是正式产品文档，保留在 `temp/` 供核对；此文件是本 change 的正式验证结论。

## 2. AC 与自动化证据

测试文件缩写：

- P：[publication](../../../services/api/tests/integration/test_integration_publish.py)
- C：[query config integration](../../../services/api/tests/integration/test_integration_query_config.py)；CU：[query config unit](../../../services/api/tests/unit/integration/test_query_config.py)
- E：[executor](../../../services/api/tests/integration/test_integration_executor.py)
- Q：[query API](../../../services/api/tests/integration/test_integration_query_api.py)
- R：[request parser](../../../services/api/tests/unit/integration/test_request.py)；J：[JSON encoder](../../../services/api/tests/unit/integration/test_encode.py)
- A：[apps](../../../services/api/tests/integration/test_integration_apps.py)；H：[authentication](../../../services/api/tests/integration/test_integration_auth.py)
- L：[quota](../../../services/api/tests/integration/test_integration_quota.py)；S：[runtime](../../../services/api/tests/integration/test_integration_runtime.py)
- M：[monitor](../../../services/api/tests/integration/test_integration_monitor.py)
- D：[query schema/role](../../../services/api/tests/integration/test_integration_schema.py)；DP：[deployment behavior](../../../scripts/tests/query-deploy.test.py)
- UI-D：[api-detail.test.tsx](../../../apps/web-admin/src/pages/sync/api-detail.test.tsx)
- UI-A：[integration-apps.test.tsx](../../../apps/web-admin/src/pages/sync/integration-apps.test.tsx)
- UI-M：[query-monitor.test.tsx](../../../apps/web-admin/src/pages/sync/query-monitor.test.tsx)
- UI-S：[settings.test.tsx](../../../apps/web-admin/src/pages/sync/settings.test.tsx)

下表“通过”指所列自动化证据已经实际运行，不替代尚未执行的视觉验收或 TEST 网络环境验证。

| AC-FR-ENTRY- | 对应证据 | 结论 |
|---|---|---|
| 016-01 | P `test_publish_unpublish_republish_keeps_code` | 通过 |
| 016-02 | P `test_copy_gets_new_code_and_no_grants`、`test_stale_revision_publish_returns_409_and_keeps_state` | 通过 |
| 016-03 | E `test_shared_table_returns_both_rules_rows_for_tenant`；本地 HTTP 读取发布前已写入的 PO | 通过 |
| 016-04 | P `test_pause_or_disable_keeps_published`；Q `test_unpublish_blocks_both_instances_and_keeps_rows` | 通过 |
| 016-05 | P `test_deleting_rule_publish_returns_409`、`test_code_collision_retries_and_deleted_code_is_not_reused`；H `test_unpublished_and_deleting_return_404` | 通过 |
| 017-01 | CU `test_header_lines_default`；C `test_get_returns_derived_then_saved`；UI-D 隐藏列/预览/保存测试 | 通过 |
| 017-02 | E `test_sql_step_only_configured_tables_returned`；C `test_put_invalid_config_returns_422_and_keeps_old`；CU 输出冲突/关联验证 | 通过 |
| 017-03 | E `test_no_synced_at_column`；CU `test_missing_synced_at_is_not_an_error` | 通过 |
| 018-01 | Q `test_header_post_returns_nested_json_case_insensitive_headers`；实际两个 HTTP 实例调用 | 通过 |
| 018-02 | R `test_extra_fields_rejected`、`test_missing_required`、`test_invalid_json_and_content_type`；Q `test_get_does_not_query`、`test_auth_checked_before_body` | 通过 |
| 018-03 | R `test_from_and_ms_are_equivalent`；E `test_since_threshold_inclusive`；两个实际实例的 from/timestemp/存量查询 | 通过 |
| 018-04 | R `test_both_time_fields_rejected`、`test_invalid_date_rejected`、`test_timestemp_rejects_bool_string_float_and_out_of_range` | 通过 |
| 019-01 | E `test_header_and_two_lines_nested_once`；实际 HTTP 返回一个表头及两行完整明细 | 通过 |
| 019-02 | E `test_empty_children_and_single_step_shapes`、`test_lines_only_groups_without_fake_header`、`test_object_child_with_two_rows_is_ambiguous` | 通过 |
| 019-03 | J `test_amount_bigint_bool_null_json_and_timestamp`、`test_date_time_uuid_and_unicode`；实际金额 `1234.50` 保留标度 | 通过 |
| 019-04 | Q `test_header_post_returns_nested_json_case_insensitive_headers`；UI-D 调用文档及嵌套示例 | 通过 |
| 020-01 | E `test_101_documents_two_pages` | 通过 |
| 020-02 | E `test_page_past_end_is_empty`；R `test_page_bounds`、`test_runtime_page_defaults_and_boundaries` | 通过 |
| 020-03 | E `test_concurrent_sync_does_not_mix_versions_in_one_response`；调用文档说明跨页不承诺固定快照 | 通过 |
| 021-01 | H `test_missing_wrong_body_only_or_disabled_returns_401`；Q `test_auth_checked_before_body` | 通过 |
| 021-02 | Q `test_revoke_then_disable_on_two_instances`；实际停用后两个 HTTP 实例均 401 | 通过 |
| 021-03 | H `test_grants_are_pairs_not_cartesian`；UI-A 配对授权测试 | 通过 |
| 021-04 | E `test_shared_table_child_rows_stay_in_tenant`、`test_missing_tenant_column_returns_403_without_query`；CU 不可验证关联/nullable identity 验证 | 通过 |
| 022-01 | A `test_create_generates_unique_random_credentials`、`test_invalid_grant_or_limit_returns_422_and_saves_nothing`；浏览器实际创建 | 通过 |
| 022-02 | Q `test_disable_app_does_not_touch_sync`；实际停启后数据仍可查询 | 通过 |
| 022-03 | A `test_rotate_keeps_appid_and_sets_previous`；H `test_previous_secret_expiry_uses_database_clock`、`test_immediate_rotation_rejects_old`；实际两实例新密钥 200、旧密钥 401 | 通过 |
| 023-01 | A `test_list_and_detail_show_full_secret_no_store_and_audit_view`、`test_user_session_or_owner_gets_401`；UI-A 完整显示/复制/存储测试；浏览器实际可见且未持久化 | 通过；真实剪贴板未验收 |
| 023-02 | A `test_db_stores_only_ciphertext`、`test_swapped_cipher_does_not_decrypt` | 通过 |
| 023-03 | Q `test_every_outcome_logged_safely`、`test_unexpected_exception_does_not_log_sensitive_exception`；DP `test_compiled_integration_routes_and_log_redaction` | 通过 |
| 024-01 | L `test_rate_is_shared_across_two_replicas`、`test_simultaneous_rate_checks_cannot_exceed_limit`、`test_concurrency_limit_and_release`、`test_other_app_unaffected`；Q 双实例限流 | 通过 |
| 024-02 | E `test_child_rows_over_limit_returns_413`、`test_response_byte_limit_is_not_silent_truncation`、`test_statement_timeout_returns_504_and_connection_recovers`、`test_pool_exhausted_returns_503` | 通过 |
| 024-03 | S `test_invalid_save_keeps_values`、`test_save_bumps_revision_and_audits`；L 协调失败测试；E `test_pool_runtime_change_and_cancel_discard_connection`；UI-S 验证/409/独立保存测试 | 通过 |
| 025-01 | [test_sync_targets.py](../../../services/api/tests/integration/test_sync_targets.py) `test_without_reader_queries_use_read_only_write_account`、`test_same_reader_reuses_writer_password`、`test_missing_separate_reader_cipher_does_not_use_writer`；Q `test_writer_queries_and_heartbeat_without_separate_reader`；DP `test_sync_reader_has_only_select_on_existing_and_future_tables`；D `test_query_role_cannot_write_business_tables`；[test_sync_db_roles.py](../../../services/api/tests/integration/test_sync_db_roles.py) `test_reader_cannot_write_or_ddl`、`test_reader_cannot_connect_business_db`、`test_reader_cannot_connect_other_sync_db` | 新账号复用定向回归通过（§8）；独立 reader ACL 及业务库角色证据保留 |
| 025-02 | [test_sync_registration.py](../../../services/api/tests/integration/test_sync_registration.py) `test_confirm_unaffected_when_query_tables_locked`、`test_level2_registers_only_after_final_approval` | 确认故障隔离通过；最终复核登记常规回归通过，未单独对最终复核故障注入 |
| 025-03 | DP 编译路由/健康配置；Q `test_healthz_reports_db_down`；本地实际停止 query-1，query-2 继续 200，监控标记 query-1 不存活 | **部分通过；TEST 已部署但查询副本均不健康（§7），Caddy 健康剔除、全失效与滚动更新待配置口令后验证** |
| 026-01 | Q `test_every_outcome_logged_safely`；M `test_find_by_request_id_and_outcome`、`test_auth_log_has_no_app_name`；实际 requestId 检索 | 通过 |
| 026-02 | M `test_merged_stats_100_requests`；UI-M API 合并概览/趋势/维度测试 | 通过 |
| 026-03 | M `test_health_shows_backlog_and_unreachable_target_while_queries_succeed`、`test_stale_node_marked_not_alive`；UI-M 独立健康/积压及真实浏览器刷新 | 通过 |
| 027-01 | P `test_filter_by_api_status`；UI-D `shows independent publication status, a stable copyable code and an API filter`；原 rules/targets 回归；实际发布对话框与状态 | 通过 |
| 027-02 | UI-D `shows three tabs and changes the nested sample when an output column is hidden`、`documents POST header credentials, both mutually exclusive time inputs and no extra wrapper`、`only lists apps with an exact grant for the selected rule`；实际查询配置与文档检查 | 通过 |
| 027-03 | UI-A `maintains tenant and rule grant pairs without creating cross-product permissions`、`requires confirmation for status changes and sends the current revision`；UI-M `filters call metadata by outcome and requestId and links to apps and rules`；实际应用管理及 requestId 检索 | 通过 |
| 027-04 | UI-A `shows an empty state instead of credentials when no apps exist`、`refreshes conflicting apps and does not automatically retry the edit`；UI-M `shows localized failure feedback for monitoring requests`、`shows loading feedback while aggregate data is pending`、`supports Chinese navigation, metric and health copy`；A/C/S/M/P 普通会话 401；真实中英文 DOM 验证 | 自动化通过；**可见主题布局/截图未验收** |

## 3. 实际浏览器与双实例走查

另建本地数据库 `saiflow_dev_sync_query` 与目标库 `saiflow_sync_browser`，只为浏览器走查使用；使用实际业务 API、实际最小权限查询角色及独立只读目标账号，不使用静态 mock 指标。业务 API 端口 8000，查询实例端口 28001/28002，web-admin Vite 端口 5175。未启用受限开发登录捷径，使用实际管理员登录流程。未配置外部 OCR、邮件或付费调用。

| 操作 | 实际观察 |
|---|---|
| 登录与规则发布 | 未登录重定向；管理员登录后规则列表显示独立状态。发布对话框展示存量/共表说明；保存后生成 `R_R55ZGF2X` |
| 接口详情 | 实际目标表/列、关联数组、类型预览与索引建议；UI 选择 `official_at` 后保存，GET 确认 `synced_at_column=official_at` |
| 调用文档 | POST 路径、Header 凭据占位、from 示例、1796058000000 毫秒示例均存在；无 stepKey |
| 新建应用 | UI 创建 Browser ERP，授权严格为 `(tenant=1, rule=1)`，生成随机凭据；明文在页面常显，localStorage/sessionStorage 不含密钥 |
| 查询 | 两实例各执行存量、from、timestemp；均 200，历史 PO-1024、一份表头、两行明细、金额字符串 `1234.50`；bool timestemp 400、未授权租户 403 |
| 轮换 | UI 选择立即失效；两实例使用新密钥 200、旧密钥 401 |
| 停启 | UI 经确认停用后两实例均 401；重新启用后恢复；未改目标表数据 |
| 查询监控 | 显示实际合并调用统计、成功率、P95、错误分布、应用/规则统计、两个节点/目标健康和独立积压；中英文切换正确 |
| requestId 检索 | 输入真实 requestId 后仅显示对应成功记录；手动刷新后输入保留 |
| 单副本停止 | 停止本次创建的 query-1，直接请求该端口连接失败；query-2 继续 200；刷新监控显示 query-1 Not alive、query-2 Alive |
| 运行设置 | 当前值/范围/说明存在；UI 单独保存查询超时 12 秒，GET 确认，日志保留仍 30 天，同步 enabled 未改变 |
| 退出 | 退出后回登录页；接入应用管理接口返回 401 |

证据：[HTTP 结果](../../../temp/sync-query-api/browser-http.log)、[中文监控 DOM](../../../temp/sync-query-api/browser-monitor-zh.txt)、[英文监控 DOM](../../../temp/sync-query-api/browser-monitor-en.txt)、[单副本停止后 DOM](../../../temp/sync-query-api/browser-monitor-survivor.txt)、[运行设置 DOM](../../../temp/sync-query-api/browser-runtime.txt)、[空应用 DOM](../../../temp/sync-query-api/browser-apps-empty.txt)。

**浏览器限制：** `take_screenshot` 返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`，内置浏览器为 hidden、visible=false。可执行 DOM 输入/点击、检查页面结构与实际网络请求；没有取得截图，没有完成可见布局、真实指针点击位置和剪贴板权限验收。未换工具绕过可见视图限制。

已退出管理员并停止本次启动的业务 API、两个查询实例和 Vite；原有本地 PostgreSQL 测试运行时未停止。临时沙箱与证据保留用于复现，不删除或覆盖共享数据。

## 4. TDD 补充回归

除各任务的 RED→GREEN 记录外，最后阶段对三个实际行为问题先观察失败，再修正并运行全套：

1. 发布状态筛选：后端实际参数为 `api_status=PUBLISHED|UNPUBLISHED`，不是 `api_published`；回归测试使用真实 OpenAPI 参数名。证据 [filter-contract-red.log](../../../temp/sync-query-api/filter-contract-red.log)。
2. 监控关联规则跳转：`?ruleCode=` 原先未生效；增加选定规则且不显示其他规则的测试，随后实现 URL 可清除筛选。证据 [rule-link-red.log](../../../temp/sync-query-api/rule-link-red.log)。
3. 监控概览延迟返回时，AntD Space 重用条件子元素导致调用记录输入重置；新增输入保留回归，再给调用记录区域稳定 key。证据 [monitor-input-red.log](../../../temp/sync-query-api/monitor-input-red.log)。

修正后的管理端全套 201 项及全仓 1209 项均通过；后端全量 2279 项通过。

## 5. 实施裁定及代价

以下按主题汇总 Native 临时账本的全部裁定；原始账本顺序保留在 `temp/sync-query-api/progress.json`。这些裁定不是新增需求，安全账号/主密钥方案和 30 天保留由负责人明确批准。

| 裁定 | 原因 | 若判断错误的代价/限制 |
|---|---|---|
| ADR 接受及凭据边界生效先等负责人批准，实际 OpenAPI 生成后再链接 | Native 执行方式不等于安全策略授权 | 需要经过明确确认点，不静默推进 |
| 曼谷 2026-12-01 00:00:00 对应 1796058000000 | 独立时间换算纠正旧年份 fixture | 错误 fixture 会掩盖时间筛选问题 |
| 实际任务顺序 1,2,4,3,6,5,7–19 | reader 消费 runtime；发布消费已验证查询配置 | 接口依赖顺序错误会导致缺失实现 |
| 临时账本与辅助文件放 temp/sync-query-api | 仓库临时产物隔离规则优先 | 不直接使用 skill 默认临时目录脚本 |
| rule_code FK 使用具名 use_alter，测试依元数据清理 | 编号登记表与规则存在环状外键 | 需要显式 DDL 创建顺序 |
| NO_PROXY 移除仅限本地测试/沙箱进程 | 工作站 IPv6 proxy exclusion 使 HTTPX 构造失败 | 本地未验证工作站代理排除配置，生产配置不变 |
| lc_messages=C 只配置到新建的本地测试 PostgreSQL | 既有权限错误分类依赖英文消息 | 既有本地化服务端错误分类限制未解决 |
| reader 未填时返回 skipped=true、ok=true | 同步允许不配置 reader，不把“未检查”伪装为验证成功 | 消费者必须查看 skipped |
| 权限 ACL 测试中暂时取消会话只读，另测会话只读默认值 | 需同时证明 25006 与实际 42501 权限拒绝 | 单条 ACL 测试不单独证明会话只读 |
| DOCUMENT 非空唯一身份及无租户子关联必须有真实全局唯一证据；LINE_GROUP 同表按租户组限定 | 人工命名 job 列或 tenant+job 唯一不证明全局归属 | 不可验证 schema 必须显式安全配置 |
| tenant ID 超 signed bigint、非有限 JSON 数值拒绝 | 现有租户存储 bigint；JSON 不允许 NaN/Infinity | 超范围文本 400，异常目标 float 安全拒绝 |
| 超时用持表锁验证，不用 pg_sleep view | 查询只接受已验证目标表，catalog 不包含 view | 覆盖真实表阻塞，不覆盖任意 view |
| target revision 或池/超时变更重建 reader pool；子游标有界，json 无唯一键时用文本排序 | 两副本设置即时生效；避免无界缓存及 json 不可排序 | 运行编辑造成池更替；非键排序受时限约束但成本较高 |
| LINE_GROUP 子关联必须使用分组身份 | 不匹配 parent 会造成不可验证的关联 | 原先不可用的人工配置被拒绝 |
| 跨副本配额复用 bigint-safe xact_lock | app ID 超 int32 时两个整数锁签名会失败 | 沿用既有锁 helper 的身份位数假设 |
| psycopg pool 异常固定安全分类，不记录连接或业务值 | 底层 rollback/reset 诊断可能含敏感信息 | 安全诊断少于底层原始异常 |
| query app 与业务 app 一样惰性构造；OpenAPI 两 Header scheme 明确 AND | 导入/导出不需生产配置；框架默认多 API-key scheme 是 OR | 需在真实导出后修正安全元数据 |
| 以实际 YAML/Caddy adapt/psql 测部署行为，不新增源码行断言 | 源码文本不证明路由/权限；本地没有 Docker | Docker 网络与健康剔除需 TEST 验证，独立脚本需要本地工具 |
| 未提交阶段用生成前后 hash 判断幂等，不要求 git status 全空 | 用户未授权提交，工作区自然有合法改动 | hash 只证明生成内容稳定，不证明无关文件清洁 |
| 规则编号跳转筛选已返回的管理员规则，不发明后端参数 | 实际列表 API 没有 ruleCode 参数 | 跟随既有列表加载范围；不是新增服务端检索能力 |
| 浏览器另建沙箱，不在正在执行 pytest 的业务/目标表上播种 | 避免全量测试 truncate 与 UI 验证互相干扰 | 增加本地沙箱清理事项；只新增独立本地角色/数据库 |
| 浏览器仅记录真实 DOM/HTTP，不声称取得截图或通过视觉验收 | 原生可见视图不可用 | DOM 不证明指针位置、视觉布局或剪贴板权限，仍需可见浏览器验收 |
| 本地副本停止与编译的 Caddy 配置不等价于部署故障路由通过 | 本地无 Docker，TEST 未授权部署 | AC-025-03 保留部分完成，待 TEST 实际验证 |
| 独立审查工具被禁用后不换入口绕过、不以作者检查替代 | general-purpose Agent 被 disallowedTools 拒绝 | 需启用授权审查或安排独立人工审查，交付门禁保持开放 |

## 6. 未完成项及交付门禁

1. **独立全量代码审查未执行。** 按 Native 约定调用一次 general-purpose reviewer 时，工具返回 `Agent type 'general-purpose' is disabled via disallowedTools configuration`。没有换入口、身份或协作通道绕过，没有把作者检查标作独立审查。需允许该审查工具或安排人工独立审查后才能关门。
2. **可见浏览器截图与视觉验收未执行。** 当前 browser-use 的可见 surface 不可用，见 §3；需在可见浏览器中确认布局、指针交互与复制。
3. **AC-FR-ENTRY-025-03 的 TEST Caddy 健康剔除未执行。** 本地仅证明双实例真实 HTTP 与停止一个实例后的另一个可用。TEST 已部署，但两个副本均不健康（§7），须先在 TEST 配置 `QUERY_DB_PASSWORD` 再验证单副本剔除、全失效与滚动更新。
4. **TEST 查询服务不可用。** `722e1bf` 部署后 `/api/integration/healthz` 仍为空体 503。环境维护者须核查 TEST `/opt/saiflow/.env` 的 `QUERY_DB_PASSWORD`、对应业务库查询角色登录及两副本日志；若缺失，配置后重新部署。无服务器登录权限，尚未直接确认原因。2026-12-06 负责人修订后，`SYNC_READER_PASSWORD` 与界面独立只读账号不再是查询或发布的前置条件，见[部署说明 §3.3](../../../docs/deployment/README.md)。
5. 用户功能验收未完成；未授权归档与生产。若未来归档，顺序保持 `result-sync-db` → `sync-rule-delete-tenant-select` → `sync-query-api`。
6. **证据提交的 TEST 再发布受磁盘空间阻塞。** `2d87dd8` 的 CI 47607351547 五项验证及 TEST 门禁均通过，部署于 2026-12-06T04:31:04Z 失败；镜像拉取写入 containerd 时返回 `no space left on device`。三个站点仍健康且运行 `722e1bf`。需维护者释放或扩容 TEST 存储后再正常部署，未自行清理镜像、卷或数据，未绕过门禁或反复重试。

因此此记录不是“可直接发布/合并”的批准，也不是全部验收完成声明。

## 7. TEST 发布记录（2026-12-05）

| 项 | 结果 |
|----|------|
| 提交 | `67e6f44`、`4935065` 推送到 `develop`；CI 47453318746 的 stack 作业恢复演练失败：`pg_restore: role "saiflow_v3_query" does not exist`，自动部署被门禁跳过 |
| 修复 | 已合并的 PR #3（`caed51e`、`e6f6c9e`）使恢复演练预建 `db-roles.sql` 中的全部业务账号；PR #2（`8463551`）稳定了登录事件循环计时测试 |
| CI 与部署 | CI 47537697076（`fdda9a0`）backend、frontend、contract、scripts、stack 全部成功；`test-deploy-gate` 与 `deploy-test / deploy` 成功，完成于 2026-12-05T15:58:54Z |
| 站点健康 | `dev-saiflow-app`、`dev-saiflow-admin`、`dev-saiflow-line` 的 `/api/v1/health` 均为 `status=ok`、`database=ok`、`version=fdda9a02850737b3221aafeff6e8c54aa13b7e9a` |
| 查询服务 | `https://dev-saiflow-app.aibaba.asia/api/integration/healthz` 连续 4 次 503 且无响应体；未认证 `POST /api/integration/v1/query` 也是 503，即 Caddy 无健康上游。推断为 TEST `.env` 未配置 `QUERY_DB_PASSWORD`，`saiflow_v3_query` 仍为 NOLOGIN；无服务器登录权限，未直接确认 |
| 未执行 | 单副本剔除、全失效、滚动更新（AC-025-03）；TEST 登录后功能验收；生产部署 |

## 8. 默认复用同步写入账号（2026-12-06）

负责人要求：“同步库的只读账号与同步写入账号相同即可，无需再配置独立的只读账号”。对应 FR-ENTRY-016、025、027；delta spec、plan、ADR-013、架构与部署说明已同步修订。此前 §1–7 保留为原实现的历史证据，不代表本次全量回归结果。

### 8.1 行为与安全边界

- reader 未填或用户名等于 writer 时，直接使用 writer 的用户名及已有加密口令，无需第二套口令；同用户名保存时清除独立 reader 密文，独立 reader 检查明确标为 skipped。
- 发布、请求解析后的目标加载及心跳不再把 reader 配置当作前置条件。
- 独立 reader 仍可选；配置后使用其凭据，密文缺失或无法解密必须拒绝，不能静默回退到权限更大的 writer。
- 查询连接保持 `default_transaction_read_only=on`，执行器保持 `REPEATABLE READ, READ ONLY`，SQL 仍只由验证过的配置生成 SELECT；原有租户边界、写入账号最低权限、业务库不可连接检查保持不变。
- writer 自身仍有 DML 权限，其他非只读会话可写；这不等于账号权限级只读。可选独立 reader 才提供数据库 ACL 隔离。部署 writer 连接上限从 5 调整为 17，保留同步预算并容纳两个查询副本。
- 业务配置/鉴权/日志使用的 `saiflow_v3_query` 仍独立，`QUERY_DB_PASSWORD` 仍是 TEST 查询服务的必要配置，不因复用目标 writer 而免除。

### 8.2 TDD 与自动化结果

| 验证 | 实际结果 | 证据 |
|---|---|---|
| 初始需求 RED | 无 reader 的发布/鉴权、同账号检查及查询连接共 4 failed、38 passed，失败符合旧策略 | [reader-red.log](../../../temp/sync-query-api/reader-red.log) |
| 两个凭据边界 RED | 同用户名仍索要第二套口令；独立用户名缺密文未拒绝；2 failed，随后针对性修正 | [reader-boundary-red.log](../../../temp/sync-query-api/reader-boundary-red.log) |
| 串行定向回归 | targets、auth、publish、query_api 共 **58 passed in 64.45s**；包含两副本查询/心跳及 UPDATE、DELETE、DDL 被只读会话拒绝 | [reader-final-targeted.log](../../../temp/sync-query-api/reader-final-targeted.log) |
| 后端规范 | `ruff check .` 通过；`ruff format --check .`：448 files already formatted | 会话命令结果 |
| 后端全量 | 单独执行 `bash ../../temp/sync-query-api/pytest.sh -q`，**2283 passed in 1057.33s**，退出码 0，无失败/跳过 | [reader-suite-final.log](../../../temp/sync-query-api/reader-suite-final.log) |
| 全前端仓库 | `pnpm -r lint && pnpm -r test && pnpm -r build` 退出码 0；**1211 测试通过**：api-client 5、ui 210、line-mini 447、web-admin 203、web-pc 346 | [reader-workspace-final.log](../../../temp/sync-query-api/reader-workspace-final.log) |
| 部署脚本全套 | 所有 `scripts/tests/*.test.sh` 退出码 0；17 组、437 断言通过；sync-db 单组 18 passed、0 failed | 会话任务 b7umqkmdk 输出 |
| 实际部署权限与路由 | 本地实际 psql 角色/权限、Compose 与 Caddy adapt；`query-deploy.test.py` **4 tests，OK**，退出码 0 | [reader-deploy-final.log](../../../temp/sync-query-api/reader-deploy-final.log) |
| 规格与空白 | `openspec validate sync-query-api --strict` 有效；`git diff --check` 通过 | 会话命令结果 |

前端保留 §1 所述既有警告。曾将两个 pytest 运行并发指向同一可丢弃测试库，产生 fixture 主键冲突；该污染运行已停止并排除，只采用重新串行执行的结果。未修改真实用户记录。

### 8.3 实际页面与 HTTP 复验

重新启动 §3 的本地实际业务 API、web-admin 与两个查询副本，使用独立浏览器沙箱，不与 pytest 共享业务表。

1. 目标编辑页面实际展示“reader 可选、留空使用 writer 的只读会话”帮助；口令不回显。清空 reader 后检查成功、reader 检查为 Skipped，保存成功。
2. 沙箱原先缺 writer 的 TEMP 权限且业务库 PUBLIC 可连接，检查如实失败且 Save 禁用；只修正本次可丢弃沙箱的授权后再测成功，未放宽业务库隔离检查。
3. UI 对 Browser PO 执行取消发布，再通过真实发布对话框重新发布；目标无独立 reader，状态回到 Published，编号保持 `R_R55ZGF2X`。证据：[重新发布 DOM](../../../temp/sync-query-api/reader-browser-republished.txt)。
4. 两查询副本分别执行存量、from、timestemp，6 次均 200；PO-1024、一份表头、两行明细、金额字符串 `1234.50`；bool timestemp 返回 400，未授权租户返回 403。证据：[reader-browser-http.log](../../../temp/sync-query-api/reader-browser-http.log)。
5. 再将 reader 用户名填写为 writer，两个口令输入均留空，检查通过且 reader 检查为 Skipped；实际保存成功，两副本再执行 6 次合法查询均 200，400/403 边界保持。证据：[同账号保存 DOM](../../../temp/sync-query-api/reader-browser-same-account-saved.txt)、[同账号 HTTP](../../../temp/sync-query-api/reader-browser-same-account-http.log)。
6. 当前页面控制台 error/warn 列表为空。浏览器仍仅完成 DOM 与实际请求验证，§3 的可见截图/视觉验收限制未关闭。
7. 复验后通过 UI 退出管理员，停止本次启动的业务 API、两个查询副本和绑定 127.0.0.1 的 Vite；保留原有 Vite 与本地 PostgreSQL，不停止其他用户进程。

### 8.4 TEST 状态

- 前次错误提示修订提交 `3a331a9499d8ccab759e3333ca67f6dae97ec370` 的 CI 47602833698 全部成功，`deploy-test / deploy` 于 2026-12-06T03:38:05Z 成功；该提交不含本节账号复用代码。实际复查 TEST app `/api/v1/health` 返回 200，版本为该完整 SHA；`/api/integration/healthz` 仍返回空体 503。
- 本次账号复用提交 `722e1bff53a5c78775189ef27f8f26ad9627246d` 已推送 develop。CI 47605978831 的 backend、frontend、contract、scripts、stack、test-deploy-gate 全部成功；`deploy-test / deploy` 于 2026-12-06T04:14:06Z 成功。监看曾因 GitHub API HTTP 502 中断，查询实际状态后确认并非 CI 失败，未重跑或绕过门禁。
- TEST app、admin、line 的 `/api/v1/health` 均 200，`status=ok`、`database=ok`，版本均为上述完整 SHA；查询 `/api/integration/healthz` 仍空体 503。部署日志只确认两个查询容器重建并启动，不证明查询健康；独立业务库账号配置/副本故障原因仍需环境维护者核查，未直接读取服务器凭据。
- 后续证据提交 `2d87dd85c564979fb3c906e98bbb36b12a72c535` 只补充本验证记录，应用代码与已验证 `722e1bf` 相同；已推送并正常走 Actions。CI 47607351547 五项验证及 test-deploy-gate 均成功；部署在镜像拉取阶段因 TEST containerd 存储 `no space left on device` 失败，结束于 2026-12-06T04:31:04Z。证据：[部署失败日志](../../../temp/sync-query-api/reader-evidence-deploy-failure.log)。
- 失败后实际复查三个站点仍 200、database=ok、版本 `722e1bff53a5c78775189ef27f8f26ad9627246d`；查询健康仍空体 503。未擅自清理服务器镜像/卷/数据、未回滚、未重跑或绕过流水线。需维护者先解决存储空间，并核查独立业务库查询账号与副本日志。
- 本次失败补记暂保留为本地未提交改动，不再推送以免在空间阻塞时触发新发布；无关产品手册及 temp 凭据仍未纳入提交。
- 独立审查、可见视觉验收、TEST 故障切换和负责人功能验收继续开放；不归档、不部署生产。

## 9. 2026-12-06 无独立 QUERY_DB_PASSWORD 部署修订

### 9.1 授权、修正与边界

负责人说明服务器磁盘空间已释放，要求重部署 TEST 并核查查询健康；`QUERY_DB_PASSWORD` 无需配置，使用同步库账号。目标查询已默认使用同步 writer；本次补齐业务配置库口令自动复用：`QUERY_DB_PASSWORD` 未设置/为空时，Compose 的 `DB_PASSWORD` 与角色初始化均使用 `SYNC_DB_PASSWORD`，显式独立口令优先，两者均为空才禁用登录。

业务配置、鉴权、配额、记录和心跳仍使用受限 `saiflow_v3_query` 身份，不给同步 writer 授予业务库 CONNECT，query 仍不能修改业务表。复用的是服务端口令而不是业务角色；共用口令泄露可用于登录查询角色，凭据隔离须显式配置独立口令。映射 FR-ENTRY-025 / AC-FR-ENTRY-025-04；规格、方案、ADR-013 与部署说明同步修订。§8.1 的独立口令必需描述为前版历史，本节取代该配置要求。

### 9.2 验证

- 修正前实际 TEST `/api/integration/healthz` 返回空体 503，仍未直接查看服务器秘密；不能仅据此证明服务器口令缺失。
- RED：实际 psql 回归在未设置和空查询口令时均观察到 NOLOGIN，Compose 也未选用同步口令；5 项测试共 3 failures（含两个 subTest）。证据：[query-password-red.log](../../../temp/sync-query-api/query-password-red.log)。
- GREEN：实际角色、ACL、Compose 和 Caddy 测试 **5 tests，OK，1.099s**；包含两者均空禁用、独立口令优先、默认口令可登录，writer 实际连接业务库被拒绝，query 修改业务表被拒绝。证据：[query-password-final.log](../../../temp/sync-query-api/query-password-final.log)。
- `ruff check` 与 `ruff format --check` 对部署测试通过；全部 17 组 `scripts/tests/*.test.sh` 退出码 0。脚本顺序断言已适配按名字传递同步口令；不再把变量名出现误判为创建同步库。现有镜像清理代码及其额外测试保留在工作区，不属于本次提交。
- `openspec validate sync-query-api --strict`、`git diff --check` 与 tracked secrets 检查通过。应用代码和前端本次未变；后端、前端与容器栈全量仍由本次 Actions 门禁验证，不引用上次结果替代本次门禁。
- 本机无 Docker CLI，未声称本地实际 Compose 渲染或容器验收；TEST 实际双副本健康及请求验证待部署完成。

### 9.3 TEST 发布

待本次提交经正常 CI 与 TEST 部署完成后补记实际 SHA、运行及健康结果；不绕过门禁、不清理服务器数据、不部署生产。
