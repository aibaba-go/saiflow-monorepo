# 同步规则删除与限定租户选择验证

- 日期：2026-12-04
- 需求：FR-ENTRY-010；验收规格：`specs/result-sync/spec.md` 的 AC-12 … AC-22。
- 范围：同步规则删除及同步库清理；新建、编辑、复制规则的租户搜索选择。
- 发布目标：仅 TEST；不部署生产，不合并 develop/main，不用真实用户记录做删除测试。
- 交付状态：代码提交 `3bd13b3330ec2c49486992e14cf255fd4725ce43` 已通过本地后端 2085 项、前端 1171 项与最终 CI 五项门禁，并成功发布到 TEST；迁移与三站健康检查通过。登录后的真实功能验收待负责人执行。

## 实施进度与提交

| 任务 | 证据 | 状态 |
|---|---|---|
| Task 1 租户名称、复制与编辑后端 | `350d67d`；租户相关集成测试通过 | 完成 |
| Task 2 删除规则后端与迁移 | `c6fe351`；并发修复 `16f3165`、`3bd13b3`，11 项删除回归与后端全量 2085 项通过 | 完成 |
| Task 3 生成接口客户端 | 随 `c6fe351` 提交；生成差异仅为本变更接口 | 完成 |
| Task 4 前端删除与租户选择 | `c40a5a1`；规则/向导 21 项通过，前端全量 1171 项通过 | 完成 |
| Task 5 验证与发布 | 本地全量、最终 CI 与同一 SHA 的 TEST Deploy 47171344104 通过；本记录单独提交 | 完成 |

## 测试与验收映射

| AC | 自动化证据 |
|---|---|
| 12 已同步规则清理 | `test_delete_synced_rule_cascades`：表头 2 行、明细 4 行清零；事件、状态、版本与规则删除；原任务整行与 ResultVersion 整行前后相等；删除审计 1 条 |
| 13 未登记规则直接删除 | `test_delete_never_synced_rule_immediately`；前端 immediate DELETE 列表消失 |
| 14 版本冲突 | `test_delete_revision_conflict_409`：规则输出及事件整行不变，表头/明细不变 |
| 15 不再登记同步 | `test_deleting_rule_not_registered_and_blocks_operations`；并发确认回归 `test_confirm_during_immediate_delete_keeps_job` |
| 16 阻止编辑、状态、复制、补数 | `test_deleting_rule_not_registered_and_blocks_operations`；前端 deleting 行仅有 Delete |
| 17 清理失败保留并重试 | `test_delete_retry_after_target_failure`：DELETING、failed_count、同步库数据保留，恢复后删除成功 |
| 18 新建组织租户 | 前端 `new rule selects an organization by name and retains it across wizard steps` |
| 19 全部租户 | 前端编辑/复制显式发送 null、列表显示 All tenants；既有同步登记测试覆盖未限定租户 |
| 20 编辑只影响未来登记 | `test_edit_tenant_only_affects_new_registrations`；编辑个人→组织、显式全部租户的前端测试 |
| 21 复制更换租户 | `test_copy_keeps_or_changes_tenant`；前端搜索个人租户后复制，原组织租户不变 |
| 22 复制保留原租户 | `test_copy_keeps_or_changes_tenant` 的省略 tenant_id；前端复制默认发送原 tenant_id |

额外回归覆盖：未来重试写入不阻挡 PURGE、删除期间忽略写入重试与结果删除通知、重复删除不重复登记待处理 PURGE、指定租户未选择阻止保存、删除完成后的列表自动刷新。

## RED → GREEN 与命令结果

- 后端删除端点/状态测试先失败，完成实现后通过。
- 前端首轮 18 项中 10 项因缺少删除操作、租户字段等失败；实现后通过；最终规则/向导共 21 项通过。
- 条件刷新回归先失败，加入仅 DELETING 每 5 秒刷新的逻辑后通过。
- 最终自查并发回归先出现 `sync_events_rule_id_fkey` 外键错误和等待任务锁超时；修复后 10 项删除测试全部通过（18.08 秒）。
- 全量后端：初版 2082 项通过（880.62 秒），确认并发修复后 2084 项通过（793.12 秒）；最初失败的迁移测试是旧 head=0027 断言，更新为 0028 后通过。
- 最终锁冲突回归 `test_purge_retries_finalization_after_rule_lock_released`：先失败（PURGE 事件已丢失，锁释放后规则无法继续最终删除），修复后 11 项删除回归通过（18.13 秒）；最终全量后端 2085 项通过（792.14 秒）。
- 最新 Ruff：`ruff check .` 通过，`ruff format --check .` 413 文件通过。
- 前端：`pnpm -r lint && pnpm -r test && pnpm -r build` 完成，退出码 0。
  - api-client 5、ui 210、line-mini 447、web-admin 163、web-pc 346，共 1171 项通过。
  - lint 保留 3 条既有报表 Hook 警告，无错误；测试保留 jsdom pseudo-element 的既有提示。
- 前端最终局部复核：21 项通过，`tsc --noEmit -p apps/web-admin/tsconfig.json` 通过。
- 工具运行于隔离 worktree 的 `services/api/`；使用已有 Python venv、pnpm 与 gh 的实际可执行路径，未安装额外工具或更改 CI。

本机临时证据位于仓库根 `temp/`：`pytest-sync-delete-final.log`、`pytest-sync-delete-concurrency-final.log`、`sync-rule-concurrency-red.log`、`sync-delete-frontend-red.log`、`sync-delete-poll-red.log`。最终前端全量运行的退出码及输出已在本会话核对。

## 浏览器验证

在 127.0.0.1:5298 启动真实 web-admin Vite 源码，HTTP 接口仅使用本地隔离夹具，不连接 TEST，不处理真实数据。

- 规则列表显示个人/组织名称；复制默认原租户，搜索 Siam 后选组织，复制请求 tenant_id=12，原规则仍 tenant_id=9。
- 编辑显示当前个人租户，选择全部租户保存发送 tenant_id=null，列表显示 All tenants。
- 删除二次确认说明清理范围及原任务/结果不受影响；取消不发 DELETE。
- 模拟版本冲突 409 显示错误且保留规则；重试成功进入 DELETING，行仅保留 Delete。
- 工具页面原本处于 hidden，React Query 正常暂停后台轮询；仅在本地夹具模拟 visible 并发送 visibilitychange 后，清理完成的行自动消失。自动化定时器回归也通过；不声称已在真实 TEST 前台验证此行为。
- 浏览器控制台未发现 error/warn。

真实 TEST 的登录后功能验收留给负责人；未绕过认证，也未通过恢复管理员或更换身份测试。

## 最终审查与 Rulings

按本次已确认执行方式未启用独立 reviewer；执行了单独的全差异 self-review，弱于独立审查。

- Strengths：复用 PURGE 与历史 write_intents，保证清理范围与既有同步一致；revision 与 DELETING 防止误操作；租户复用 OwnerSelect 与服务端租户存在性校验；生成客户端与新端点同步更新。
- Important findings：删除与单据确认并发时可能导致确认插入事件的外键失败或相反锁顺序死锁；worker 最终删除遇规则锁可能丢失 PURGE 而留下无法推进的规则。三项真实数据库并发回归均先失败后通过；最终本地全量后端 2085 项通过，同一提交的 CI 五项全绿。
- Declined to judge：生产发布与真实业务数据删除不属于授权范围，未执行；负责人 TEST 功能验收不由本地夹具替代。
- Deferred minors：无本变更新增的延后项；既有其他模块的 3 条 lint 警告不在范围内。

Rulings（按发生顺序）：

1. 最终清理函数命名为 `finish_rule_delete`，放在既有 sync_service 以避免服务循环依赖；接口行为不变，命名偏差只影响计划定位。
2. 生成接口随后端 Task 2 而非 Task 4 提交，保持后端提交与接口契约一致；生成范围没有扩大。
3. 既有 `sync.deleteRule` 已表示同步记录删除条件，新增操作使用 `sync.deleteRuleAction`，避免覆盖旧功能文案；若误用旧键会令旧页面文案回归。
4. 添加仅 DELETING 每 5 秒刷新，落实清理完成后规则从列表消失；保留框架默认隐藏页面不轮询，代价为后台标签需回到前台再更新。
5. 本机 uv/pnpm/gh 不在 PATH，使用既有可执行程序与 venv；没有用修改 CI 或安装依赖绕过门禁。
6. 任务 2 的最终清理检测所有剩余 SyncEvent/SyncState 而非只检测 PURGE，避免漏掉未处理记录就删除规则；可能保留规则更久，但不丢失清理线索。
7. 并发确认登记用规则 KEY SHARE 锁，删除请求对任务用 SKIP LOCKED；任务正被确认锁定时复用 `sync_events_busy` 409、保持规则原样供重试，避免相反锁顺序死锁。代价是极短的并发窗口内管理员须稍后再次删除，不牺牲确认或数据清理。

8. 最终删除遇到规则锁时，`finish_rule_delete` 返回 None，与仍有其他任务未清理的 False 区分；worker 回滚本地清理记录，保留 PURGE 等下一轮处理。同步库删除本身可幂等重试，代价为可能重复执行一次清理，避免留下无法推进的空 DELETING 规则。

## TEST 发布

- 中间提交 `16f3165` 已快进推送 feature 与发布分支，CI [47166573488](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47166573488) 的 backend、frontend、contract、scripts、stack 全部成功；不以此中间提交部署。
- 最终提交 `3bd13b3330ec2c49486992e14cf255fd4725ce43` 已快进推送 feature 与发布分支；CI [47169797326](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47169797326) 的 backend、frontend、contract、scripts、stack 全部成功，headSha 与发布分支一致。
- Deploy [47171344104](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47171344104) 成功；`headBranch=chore/ai-workflow-v2`，`headSha=3bd13b3330ec2c49486992e14cf255fd4725ce43`，镜像后缀为 `-test`。没有触发生产部署。
- 迁移日志确认 `Running upgrade 0027 -> 0028`；API、OCR、sync、reminders 和三个前端容器均启动，`remote-deploy: done`。
- APP、ADMIN、LINE 三站页面均为 HTTP 200，健康结果均为 `status=ok`、`database=ok`、`version=3bd13b3330ec2c49486992e14cf255fd4725ce43`；端口检查确认 `port 5432 closed from outside`。
- 发布前工作流已备份平台库与同步库；未通过补数、清空历史或删除真实业务记录验证功能。
- Compose 提示已有数据卷标签与声明名称不一致，并明确保留原卷；迁移与健康检查通过。本次未删除数据卷或扩大到部署配置清理。
- 首次部署状态查询遇连接超时；随后查询同一运行成功，未重复触发 Deploy。
- 完整部署日志与监控输出保存于 `temp/sync-rule-deploy-final-full.log`、`temp/sync-rule-deploy-final-watch.log`；最终后端全量证据为 `temp/pytest-sync-rule-release-final.log` 第 30 行。
- 实施计划与本验证记录单独作为证据提交，仅推送 feature 分支；发布分支保持已通过 CI 并部署的代码 SHA，不为文档提交重新部署。

## 待负责人验收

1. 新建规则在保存步骤可搜索个人/组织，或选择全部租户，不再手填租户编号。
2. 编辑显示当前租户并可修改；复制默认原租户且可更换，原规则不变。
3. 在专用验收规则上确认删除；核对其同步库数据、同步记录、历史版本清理，SaiFlow 原任务与结果保持。
4. 需要异步清理时显示删除中且仅能重试删除；清理失败显示失败记录，恢复同步库后再次删除可完成。
5. 清理完成后前台列表自动移除规则；版本过期删除返回冲突，不误删数据。
