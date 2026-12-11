# integration-consumption-lifecycle — 验证记录

实施日期：2026-12-10；最终复核及发布：2026-12-11。状态：**已提交并通过 Actions 发布 TEST，三站点及双查询副本健康**。

## 范围与授权

- 负责人已确认 R1..R6，主会话在 develop 按 Task 0..8 实施；本地实施阶段没有发布授权，2026-12-11 负责人另行明确要求“提交并部署”，本轮仅选择性提交本功能、推送 develop 并由既有 CI 自动部署 TEST，不操作 production 或归档。
- 仅维护下游处理记录、尝试与重试状态。目标业务库保持只读，不修改 OCR 结果、原任务或同步写入记录。
- 本地验证仅使用 `127.0.0.1:26435 / saiflow_test_sync_query` 及测试夹具创建的本地隔离目标库，保留数据库安全守卫；远程迁移仅由已授权的既有 TEST Actions 发布流程执行，不在远程数据库运行测试夹具或清理命令。
- 临时日志、浏览器脚本、截图和过程账本在 `temp/integration-consumption-lifecycle/`。不保留真实凭据。

## 已执行结果

| 验证 | 结果与证据 |
|---|---|
| Task 0 基线 | 18 passed / 29.67s；严格 OpenSpec 校验通过。 |
| Task 1 状态模型、迁移与权限 | 24 passed / 31.47s；本地真实角色测试 4 passed；静态角色脚本 10 passed。 |
| Task 2/3 身份版本、协议与应用上限 | 81 passed / 60.27s。 |
| Task 4/5 查询及逐条结果 | 126 passed / 158.13s；覆盖双实例、同尝试复用、0/1/2/3、竞争、回滚和配额。 |
| Task 6 管理与实时核验 | 84 passed / 131.46s；无警告。 |
| Task 7 聚焦前端 | 64 passed；包含原应用、接口详情和查询监控回归。 |
| 最终前端全量 | `pnpm --workspace-concurrency=1 -r test`：5 + 210 + 459 + 261 + 369 = **1304 passed**；完整日志 `frontend-verified.log`。 |
| 最终前端 lint/typecheck | `pnpm -r lint` exit 0；三条既有 useCallback 警告位于 line-mini ReportDetailPage、web-pc ReportDesignPage/ReportViewPage，未改动。 |
| 最终前端构建 | `pnpm -r build` exit 0，三个应用均构建通过；保留既有大 chunk 提示。 |
| 最终浏览器 | `node temp/integration-consumption-lifecycle/browser-check.cjs`：12 checks passed，runtime/console error 均为 0；`browser-final2.log`、`browser-results.json`。 |
| Python 静态检查 | 在 services/api 使用已安装 `.venv/Scripts/ruff.exe check .`、`format --check .`：全部通过，482 files already formatted。 |
| 生成契约 | 使用既有 OpenAPI exporter 与 openapi-typescript 生成，两次生成的三个文件 SHA256 相同；`generated.sha256`。没有手工编辑生成物。 |
| 本地脚本 | db-roles、compose-files、compose-config、sync-db、check-no-secrets 的既有回归分别 10/50/122/18/5 passed；其余 backup、ci-config、is-branch-head、require-deploy-branch、workflow-config、restore-check、remote-deploy、smoke-check、require-ci-success、secrets-perms、check-generated-clean、executable-bits 均 exit 0。 |
| 秘密与差异 | 实际 `bash scripts/check-no-secrets.sh` 和 `git diff --check` 通过。 |
| OpenSpec | `openspec validate integration-consumption-lifecycle --strict` 通过；result-sync 正本尚不存在，归档会拒绝 MODIFIED delta 的 INFO 仍存在，没有擅自归档前置 change。 |
| 后端首轮全量及修正 | 首轮 `pytest -q`：**6 failed, 2458 passed / 1685.83s**。失败为 test_cancellation_migration_head_and_roundtrip、test_cancellation_migration_refuses_evidence_loss 的 cancelled/needs_attention/resolved/pending 四例、test_sync_migration_roundtrip；六例均断言实际 0032 == 旧预期 0031。仅适配测试的 head/升级结果预期，没有改支付逻辑。后续数组绑定/编码的真实 RED 与测试行数误算保留在自审及原始日志中，均已处理。 |
| 最终后端全量 | 2026-12-11 在 services/api 使用已安装 `.venv/Scripts/python.exe -m pytest -v`，`REQUIRE_INTEGRATION=1` 和受保护本地数据库，独立 verified-full cache/basetemp：**2487 passed / 1304.18s (0:21:44)**，exit 0，无失败、跳过或警告摘要；`backend-verified-full.log`。 |
| 最终新增真实回归 | JSONB/六种数值数组身份 DOCUMENT/LINE_GROUP 的 scan/read/probe **14 项**，以及再次发布保留成功/删除屏蔽、同应用两个已授权规则确认隔离、A=2/B=3 双应用完整失败序列，共 **17 passed / 10.85s**；`review-typed2-green.log`。 |
| 真实权限与 Caddy 编译 | 设置既有本地 PSQL_BINARY/CADDY_BINARY 执行 `scripts/tests/query-deploy.test.py`：**6 tests / OK / 1.815s**，包括两次重复 bootstrap 后处理/历史权限、目标只读、实际 Caddy 配置编译与敏感 Header 日志过滤；`query-deploy-verified.log`。 |

前端全量曾并发出现旧 targets/wizard 两个 15s 超时；没有修改它们的业务或超时，串行全量已通过。测试日志包含既有 React act/Ant Design 提示，不声称输出完全无警告。

## 最终自审与 RED → GREEN

独立审查工具此前不可用，本轮仅主会话自审；这弱于独立审查，不声称获得外部批准。

1. JSON/数组身份：四个单元测试真实 RED（嵌套数组错误恢复为 tuple，dict/list 无法作为键）；改用规范化身份字节键、恢复嵌套 list，并按列类型适配 JSON 参数及逐值等式谓词。真实 integer[] 的两个模式再次 RED：驱动将小整数数组绑定为 smallint[]；按已知 pg_catalog 数值数组类型显式限定占位参数，保留参数化 SQL。扩大真实类型覆盖时 numeric[] LINE_GROUP 的输出再现无法 JSON 序列化的 RED；只对数据库 ARRAY 按已有规则递归编码，不改变原 JSON 对象/数组。最终 14 项真实 scan/加密还原/probe/read 全通过。
2. 查询错误分类：两个单元测试真实 RED（连接池将 QueryCanceled/UndefinedTable 提前包装为 503）；连接池仅转换 PoolTimeout，语句异常交给既有安全 HTTP 分类。与身份单元共 10 passed / 0.33s。
3. 管理处理时间、共享配额说明：两个前端测试真实 RED；列表及详情增加处理时间，双语帮助补充四类操作共享配额与 Retry-After。聚焦 18 passed，之后前端全量和浏览器通过。
4. 浏览器脚本的离屏控件和关闭按钮选择器属于测试驱动问题，修改的是临时 harness，不是生产功能；最新完整 12 项复核已通过。

Review Focus 的内容变化、并发结果、有效分页、越权/日志、快照/核验均有下面的行为测试。补充的实际数据库回归及部分 UI 边界测试属于回归覆盖，不冒称它们独立经历过 RED。

## 61 项 AC 映射

下面测试文件缩写均指真实测试，不以静态代码检查代替行为验证：

- Q：`services/api/tests/integration/test_integration_consumption_query.py`
- R：`services/api/tests/integration/test_integration_consumption_reports.py`
- A：`services/api/tests/integration/test_integration_consumption_admin.py`
- M：`services/api/tests/integration/test_integration_consumption_monitor.py`
- E：`services/api/tests/integration/test_integration_executor.py`
- P：`services/api/tests/integration/test_integration_publish.py`
- H：`services/api/tests/integration/test_integration_auth.py`
- HTTP：`services/api/tests/integration/test_integration_query_api.py`
- APP：`services/api/tests/integration/test_integration_apps.py`
- DB：`services/api/tests/integration/test_integration_consumption_repository.py`、`test_integration_consumption_schema.py`
- U：`services/api/tests/unit/test_consumption_version.py`、`test_consumption_protocol.py`、`test_integration_pools.py`
- UI：`apps/web-admin/src/pages/sync/` 下 consumption-records、consumption-monitor、integration-apps、api-detail、query-monitor 测试。

后端“已有覆盖”表示对应行为测试已在定向测试及最终 **2487 项全量** 中通过；新增真实类型、再次发布及两个完整组合也在 17 项聚焦测试中通过。UI 对应测试在最终 1304 项前端全量中通过；浏览器覆盖范围及未操作的组合另行注明，不以单元测试代替真实环境联调。

| AC | 行为测试与覆盖说明 |
|---|---|
| AC-FR-ENTRY-016-03 | E.test_shared_table_returns_both_rules_rows_for_tenant；已有覆盖。 |
| AC-FR-ENTRY-016-04 | H.test_paused_rule_still_resolves、P.test_pause_or_disable_keeps_published、HTTP.test_unpublish_blocks_both_instances_and_keeps_rows；已有覆盖。 |
| AC-FR-ENTRY-016-05 | H.test_unpublished_and_deleting_return_404、P.test_deleting_rule_publish_returns_409；已有覆盖。 |
| AC-FR-ENTRY-016-06 | Q.test_republish_preserves_success_and_deleted_versions；真实取消发布/再次发布和双副本普通/retry 全通过；目标 3 行（本租户 2 行）保持。 |
| AC-FR-ENTRY-019-03 | HTTP.test_header_post_returns_nested_json_case_insensitive_headers、U.test_canonical_precision_and_order；已有覆盖。 |
| AC-FR-ENTRY-019-04 | E.test_header_and_two_lines_nested_once、HTTP.test_header_post_returns_nested_json_case_insensitive_headers、UI 接口示例；已有覆盖。 |
| AC-FR-ENTRY-019-05 | E.test_complete_content_version、Q.test_repeated_queries_share_open_attempt、UI 示例业务/processing 分离；已有覆盖。 |
| AC-FR-ENTRY-020-01 | E.test_101_documents_two_pages、Q.test_effective_pages_after_confirmed_prefix；已有覆盖。 |
| AC-FR-ENTRY-020-02 | E.test_page_past_end_is_empty、HTTP 原分页请求校验测试及单元请求测试；已有覆盖。 |
| AC-FR-ENTRY-020-03 | E.test_concurrent_sync_does_not_mix_versions_in_one_response、test_version_and_selected_output_share_target_snapshot；已有覆盖。 |
| AC-FR-ENTRY-020-04 | Q.test_effective_pages_after_confirmed_prefix、test_retry_effective_pages；已有覆盖。 |
| AC-FR-ENTRY-020-05 | Q.test_confirm_page_then_query_first、UI 逐条调用帮助；已有覆盖。 |
| AC-FR-ENTRY-020-06 | Q.test_scan_budget_fails_without_false_page、test_lookahead_and_failed_response_not_observed、test_final_metadata_response_limit_rolls_back_issuance、test_final_state_race_is_conflict；已有覆盖。 |
| AC-FR-ENTRY-030-01 | DB.test_record_scope_version_unique、R.test_report_other_app_forbidden、A.test_delete_is_version_scoped_tombstone；Q.test_confirmation_isolated_between_two_authorized_rules 通过真实复制/配置/发布/应用授权/双副本确认查询闭环，两个已授权规则不互相过滤。 |
| AC-FR-ENTRY-030-02 | Q.test_update_subrecords_and_old_version、A.test_delete_is_version_scoped_tombstone、R.test_old_failure_cannot_overwrite_success_or_deleted；已有覆盖。 |
| AC-FR-ENTRY-030-03 | E.test_complete_content_version、test_same_content_rebuild_and_output_rename、Q.test_update_subrecords_and_old_version；已有覆盖。 |
| AC-FR-ENTRY-030-04 | Q.test_repeated_queries_share_open_attempt、U.test_single_item_result_protocol、HTTP.test_query_openapi_uses_actual_request_schema；已有覆盖。 |
| AC-FR-ENTRY-030-05 | U.test_canonical_precision_and_order、test_complete_content_version、test_minimal_identity_cipher_binds_preserved_scope、E.test_line_group_and_no_time、test_same_content_rebuild_and_output_rename；已有覆盖。E.test_json_and_array_identity_scan_read_and_live_probe 的 JSONB/六种数值数组、两模式共 14 项真实回归通过。 |
| AC-FR-ENTRY-031-01 | R.test_opposite_result_conflicts、test_retry_success_counts_once、Q.test_confirm_page_then_query_first；已有覆盖。 |
| AC-FR-ENTRY-031-02 | Q.test_repeated_queries_share_open_attempt、R.test_retry_success_counts_once；已有覆盖。 |
| AC-FR-ENTRY-031-03 | R.test_retry_success_counts_once；已有覆盖。 |
| AC-FR-ENTRY-032-01 | R.test_initial_failure_then_three_retries；已有覆盖。 |
| AC-FR-ENTRY-032-02 | R.test_initial_failure_then_three_retries、test_retry_success_counts_once、A.test_delete_is_version_scoped_tombstone；已有覆盖。 |
| AC-FR-ENTRY-032-03 | Q.test_repeated_queries_share_open_attempt、test_update_subrecords_and_old_version、M.test_current_retry_live_validation；已有覆盖。 |
| AC-FR-ENTRY-033-01 | R.test_initial_failure_then_three_retries；已有覆盖。 |
| AC-FR-ENTRY-033-02 | R.test_duplicate_report_on_two_replicas；已有覆盖。 |
| AC-FR-ENTRY-033-03 | R.test_retry_success_counts_once、test_old_failure_cannot_overwrite_success_or_deleted；已有覆盖。 |
| AC-FR-ENTRY-033-04 | R.test_initial_failure_then_three_retries、A.test_exhausted_manual_success_keeps_count；已有覆盖。 |
| AC-FR-ENTRY-033-05 | Q.test_repeated_queries_share_open_attempt、R.test_duplicate_report_on_two_replicas、test_opposite_result_conflicts、test_old_failure_cannot_overwrite_success_or_deleted；已有覆盖。 |
| AC-FR-ENTRY-034-01 | APP.test_retry_limit_default_and_application_isolation、R.test_initial_failure_then_three_retries、UI 应用级设置；R.test_two_applications_exhaust_at_their_own_retry_limits 的 A=2/B=3 完整失败序列、重复报告和耗尽过滤已通过。 |
| AC-FR-ENTRY-034-02 | APP.test_retry_limit_strict_range；已有覆盖。 |
| AC-FR-ENTRY-034-03 | APP.test_retry_limit_conflict_and_existing_snapshot；已有覆盖。 |
| AC-FR-ENTRY-034-04 | R.test_zero_retry_limit_exhausts_on_initial_failure、Q.test_first_issuance_snapshots_app_limit、test_app_limit_at_actual_first_issuance、APP.test_retry_limit_boundaries_accepted；已有覆盖。 |
| AC-FR-ENTRY-035-01 | A.test_exhausted_manual_success_keeps_count；已有覆盖。 |
| AC-FR-ENTRY-035-02 | A.test_admin_success_note_failure_and_conflict；已有覆盖。 |
| AC-FR-ENTRY-035-03 | A.test_admin_success_note_failure_and_conflict、test_admin_audit_failure_rolls_back_state_and_history；已有覆盖。 |
| AC-FR-ENTRY-035-04 | A.test_admin_session_validation_and_append_audit、test_admin_success_note_failure_and_conflict、test_exhausted_manual_success_keeps_count、DB.test_attempt_outcome_and_changes_append_only；已有覆盖。 |
| AC-FR-ENTRY-036-01 | A.test_delete_is_version_scoped_tombstone、UI 取消/确认删除；已有覆盖。 |
| AC-FR-ENTRY-036-02 | A.test_delete_is_version_scoped_tombstone、R.test_old_failure_cannot_overwrite_success_or_deleted；已有覆盖。 |
| AC-FR-ENTRY-036-03 | A.test_delete_is_version_scoped_tombstone；其他应用、原目标行和新版本覆盖。 |
| AC-FR-ENTRY-037-01 | R.test_report_scope_auth_and_entry、HTTP.test_revoke_then_disable_on_two_instances；已有覆盖。 |
| AC-FR-ENTRY-037-02 | R.test_report_reference_mismatch_uniform_forbidden、test_report_other_app_forbidden、H.test_grants_are_pairs_not_cartesian；已有覆盖。 |
| AC-FR-ENTRY-037-03 | R.test_commit_failure_and_report_timeout_are_not_success、Q.test_query_timeout_does_not_observe_and_connection_recovers、test_final_metadata_response_limit_rolls_back_issuance；已有覆盖。 |
| AC-FR-ENTRY-037-04 | R.test_sensitive_input_and_operation_logs、HTTP.test_every_outcome_logged_safely、A.test_admin_session_validation_and_append_audit；已有覆盖。 |
| AC-FR-ENTRY-037-05 | R.test_reports_share_query_quota、test_report_reference_mismatch_uniform_forbidden、test_opposite_result_conflicts、test_commit_failure_and_report_timeout_are_not_success、Q 资源限制、U 安全协议；已有覆盖。 |
| AC-FR-ENTRY-037-06 | DB.test_processing_schema_and_runtime_permissions、test_attempt_outcome_and_changes_append_only；本地真实重复 bootstrap 的 RoleTests.test_processing_permissions_survive_rebootstrap 已在最新 6 项脚本测试中通过。 |
| AC-FR-ENTRY-038-01 | A 管理列表、M.test_filters_window_and_page、UI 精确范围筛选；已有覆盖。 |
| AC-FR-ENTRY-038-02 | M.test_observed_ten_records_six_three_one、UI 独立查询监控；已有覆盖。 |
| AC-FR-ENTRY-038-03 | M.test_current_retry_live_validation、A.test_delete_is_version_scoped_tombstone；已有覆盖。 |
| AC-FR-ENTRY-038-04 | M.test_monitor_scan_limit_is_not_partial_zero、test_monitor_two_connections_and_scope、test_window_contains_start_excludes_end、test_unavailable_is_null_and_recovery_does_not_write、Q.test_lookahead_and_failed_response_not_observed；已有覆盖。 |
| AC-FR-ENTRY-038-05 | M.test_filters_window_and_page、A.test_history_page_and_adjacent_boundary_integrity、test_customer_owner_and_csrf_cannot_manage；已有覆盖。 |
| AC-FR-ENTRY-039-01 | UI.shows scoped versions and preserves the business-data boundary、saves a controlled note without reporting failure；前端全量通过。 |
| AC-FR-ENTRY-039-02 | A.test_exhausted_manual_success_keeps_count、双语状态 UI、浏览器耗尽人工成功保持 3；已有覆盖。 |
| AC-FR-ENTRY-039-03 | UI.cancel delete sends no request; confirmed delete refreshes、浏览器取消/确认删除、A 版本屏蔽；已有覆盖。 |
| AC-FR-ENTRY-040-01 | M.test_observed_ten_records_six_three_one、UI HTTP operation 与处理统计分开、浏览器观测/当前数量；已有覆盖。 |
| AC-FR-ENTRY-040-02 | UI.keeps filter context when linking exhausted records and the app、浏览器 scoped link；前端全量通过。 |
| AC-FR-ENTRY-040-03 | UI 处理中监控 unavailable/null、M 实时核验、浏览器无法核验显示破折号；已有覆盖。 |
| AC-FR-ENTRY-041-01 | UI.retry limit is per app and applies to new records only、APP 配置隔离；已有覆盖。 |
| AC-FR-ENTRY-041-02 | UI empty/error/pending、双语状态、conflicting success refreshes without retrying the operation、应用非法上限；前端全量通过。浏览器并未逐一操作全部空/等待组合。 |
| AC-FR-ENTRY-041-03 | A.test_customer_owner_and_csrf_cannot_manage、APP.test_user_session_or_owner_gets_401、U 安全输入、UI 受控分类；已有覆盖。 |
| AC-FR-ENTRY-041-04 | UI.generates all four operations with opaque report placeholders without calls、接口详情 shared quota/Retry-After、应用 0 次/新记录文案、浏览器无实际调用；前端全量通过。 |

## 已批准取舍及执行裁决

- R1：业务 items 保持原样，等长同序 processing；逐条结果，不提供批量部分成功。
- R2：完整配置内容的用途隔离 HMAC；相同内容/时间重建及 A→B→A 沿用相应版本，不伪造写入代号。
- R3：相同未回报尝试跨副本复用；首个持久化结果胜出；重复同结果幂等，相反结果冲突，删除优先。
- R4：应用严格整数 0..100/default3，实际首次签发快照，仅以后新记录采用新配置。
- R5：受控备注与独立失败操作，revision/记录锁/追加链；无恢复、清零或扩额。
- R6：实际持久化响应页才算观测；完整实时核验最多 5000 份、两个目标连接；不可核验返回 null，不声称端到端恰好一次。
- Scratch 隔离优先于技能默认 .superpowers 路径；账本和原始测试输出仍保留，代价是不能直接使用技能默认自动脚本。
- 既有 venv、缓存 pnpm 和已安装生成器替代不可用的 uv/PATH wrapper；依赖未变化，代价是记录实际命令而非声称原 wrapper 跑过。
- 角色保护用真实重复 bootstrap 验证，不追加仅检查源字符串的测试；若本地角色行为与远端版本不同，仍需后续环境验收。
- 过渡 run_query 调用在 Task 4 已移除，不保留测试兼容层；旧内部测试改为调用生产 scan/read，外部协议测试保留。
- 浏览器使用本地 Chrome、真实 React、模拟 HTTP 边界；没有访问 TEST，也没有自动执行真实 appSecret 示例，代价是未覆盖真实网络及服务联调。
- 前端并发负载超时改为串行验证，没有提高超时或改旧功能；代价是全量验证更慢。
- 自审不是独立审查；不得绕过之前的工具限制，后续合并前由负责人判断是否需要独立复核。
- 已知失败后的旧复测链只停止本会话自己启动的任务，不采用其部分全量输出；用独立 cache/basetemp 串行重跑完整套件。被中断夹具的本地残留由既有安全收尾处理，代价是重新运行耗时，不手工清理共享或远程数据库。
- 本地验证阶段保留 develop 工作区及证据，未执行提交、推送、部署或归档；当时只有本地实施授权，尚未交付 TEST。之后仅在负责人新一轮明确授权下执行本节末尾记录的 TEST 发布，不把发布健康检查冒充功能验收。

## 已知边界与下一步

1. Task 8 的本地实施与验证已完成：最终后端 2487 项、前端 1304 项通过。首轮六个旧迁移预期失败、后续聚焦 3 failed/58 passed、数值数组编码 RED 均保留历史记录；修正后真实 17 项、脚本 6 项和最终完整后端均通过，不将旧失败运行冒充通过。
2. 已停止自己启动的旧失败复测链，不使用其部分全量输出作为证据。所有数据库验证串行、cache/basetemp 独立；取消任务造成的本地测试用户残留由既有受保护夹具收尾，不手工清理共享或远程库。
3. 本地 ASGI 两实例/共享 PostgreSQL 验证不等于 Caddy 容器实际单副本故障切换；CI 容器栈、TEST 发布及双副本在线健康已通过，仍未运行容器网络失效场景或已认证下游客户端的真实处理验收。
4. 两个数据库各自一致读取，不提供跨库原子快照、固定跨页快照、客户端已收到响应证明或 exactly-once。
5. 页面历史链仅核验所展示页及相邻边界，不证明完整历史无遗漏；记录/幂等/删除屏蔽不做自动保留期清理。
6. 部分复合 AC 由多个行为测试组合覆盖；两规则隔离与 A=2/B=3 重试已有完整真实接口闭环。浏览器没有逐一操作全部空/等待组合，使用模拟 HTTP 边界；不能把静态自审或自动化测试当作额外环境实测。
7. 本功能已选择性提交并部署 TEST；全部无关工作区改动保持原样，不操作 production 或归档。本节发布后的证据补充仅保留在本地工作区，没有再次提交或推送，避免仅为补充记录触发重复的全量 CI 和部署。

## 本轮 TEST 发布证据

- 授权：2026-12-11 负责人明确要求“提交并部署”；没有使用旧轮次授权。
- 功能提交：`cba2ced465f9d4b6776c7ad6f0bcb8aef10a92d9`，66 个本功能文件；推送后远程 `develop` 与本地 HEAD 均为此 SHA，无关文档与部署脚本未纳入。
- Actions：[CI / TEST delivery 48594271516](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/48594271516)，headSha 精确匹配功能提交；backend、frontend、contract、scripts、stack、test-deploy-gate、deploy-test / deploy 全部 success。最终更新时间 `2026-12-10T16:50:27Z`（北京时间 2026-12-11）。
- 远程后端：`2487 passed / 637.44s (0:10:37)`，使用 CI 自带 PostgreSQL 及 REQUIRE_INTEGRATION=1；原始输出 `temp/integration-consumption-lifecycle/ci-backend-48594271516.log`。
- TEST 部署日志确认 `Running upgrade 0031 -> 0032`，正常更新角色、迁移、重启与健康检查。原始输出 `temp/integration-consumption-lifecycle/deploy-test-48594271516.log`；不是手工绕过 CI 迁移。
- Actions 三站点 smoke-check 全通过，数据库 5432 外网端口检查关闭。部署后再次独立 GET 核对：
  - `https://dev-saiflow-app.aibaba.asia/`：200 text/html；`/api/v1/health` 为 status=ok、database=ok、version=完整功能 SHA。
  - `https://dev-saiflow-admin.aibaba.asia/`：200 text/html；`/api/v1/health` 同上。
  - `https://dev-saiflow-line.aibaba.asia/`：200 text/html；`/api/v1/health` 同上。
- `https://dev-saiflow-app.aibaba.asia/api/integration/healthz` 四次只读检查依次返回 query-2/query-1/query-2/query-1，status 均为 ok；两个查询副本均可经现有负载均衡访问。
- 在线 `/api/integration/v1/openapi.json` 的 info.version 精确匹配功能 SHA，query、retry-query、confirm、fail 四个 POST 及 QueryResponse.processing 均存在。
- 没有自动调用真实 appSecret、确认或失败接口，没有修改真实业务数据；发布与健康证据不等于已认证客户端的完整处理验收或独立代码审查。
