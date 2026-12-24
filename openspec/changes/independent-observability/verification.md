# 独立可观测性验证记录

最新状态（2026-12-18）：TEST 已切换至原生 Grafana / Prometheus / Collector，六个后端已启用官方 Python 自动插装；真实 HTTP/数据库调用链、辅助安全日志、指标、原生浏览器与隔离故障验证通过。入口为 172.16.1.185:18080。用户旅程、Worker 业务生命周期、日志 trace-ID 自动关联、通知真实送达、公共 TLS 与生产仍不在已验证覆盖内。下方 2026-12-17 内容为保留的历史记录；当前交付以末尾原生替换和自动插装章节为准。

## 版本和环境边界

- 工作区分支为 develop，本地 HEAD 为 `66f010dea4fe0fdb75758d5f471a556721333133`；本次监控实现尚未提交，该 SHA 不包含新增监控代码。
- 只读查询时，远端 develop 为 `e1611ae4a4ccd538887b35764c5c0af3d68d7369`。没有覆盖远端，也没有合并、提交、推送或触发 Actions；独立监控随后按用户明确授权直接 SSH 发布，见 TEST 记录。
- 保留原有无关工作区修改；未访问或修改生产，未读取其他任务的 SSH 私钥。
- 本地浏览器只请求 `127.0.0.1:5198`，使用独立测试账号和临时 SQLite；这不是 TEST 环境验收。
- PostgreSQL 验证仅使用本机 `127.0.0.1:55442` 的自建隔离数据库，测试数据不属于真实业务。

## 已实现的范围

| 需求 | 实现和已验证行为 |
| --- | --- |
| FR-OBS-001 | 独立 Argon2 账号和会话、viewer/operator/admin 权限、同源 CSRF、单账号与 IP 聚合登录失败限速、审计 |
| FR-OBS-002 | 草稿和发布分离、并发版本校验、版本历史和生成新版本回滚；期望、报告及完整生效版本分离 |
| FR-OBS-003 | SQL 默认关闭、独立批准、限时原因与风险确认、HMAC 策略、本地到期与时钟回退关闭；SQL 字面量和参数过滤 |
| FR-OBS-004 | 六页中文门户、真实后端请求、缺失和过期信号显示待核实、受限日志与链路查询；旅程明确为后续未启用阶段 |
| FR-OBS-005 | 受限告警规则、持续触发、去重、确认不等于恢复、未知不恢复、独立通知状态 |
| FR-OBS-010 | 独立 Compose、CPU/内存和日志限制、存储保留配置、仅回环门户端口、无 Docker Socket；九个 TEST 服务运行，停用监控控制服务和 Collector 后当前业务 API/数据库健康仍通过 |
| FR-OBS-011 | Collector 配置、节点独立认证和签名校验、预期节点保留、能力与部分应用回执；未宣称已完成所有 SDK 或存储热应用 |
| FR-OBS-012 | 仅装配层和公共运行入口接入；异步有界队列、短出口超时、低基数路由、默认无正文和参数、启动失败开放 |
| FR-OBS-013 | 聚合白名单和限时只读巡检；精确同步 due、付款排除和 EXHAUSTED 语义；失败保留上次成功时间，不重发旧业务值 |

采集间隔和保留天数的界面值不等于 Collector/存储已完成动态应用；回执保持部分生效。内部 Worker 业务跨度和用户旅程埋点没有被虚构为已接入。

## 最新验证结果

### 监控后端和运行时

在 `services/api` 执行：

```sh
.venv/Scripts/ruff.exe format app/observability.py tests/unit/test_observability.py
.venv/Scripts/ruff.exe check app/observability.py tests/unit/test_observability.py ../monitor/monitor ../monitor/tests ../../scripts/monitoring/ci-config.py
PYTHONPATH=../monitor .venv/Scripts/python.exe -m pytest ../monitor/tests tests/unit/test_observability.py -q --basetemp=../../temp/monitor-release-final-green
```

最新补充运行使用 `--basetemp=../../temp/monitor-probe-connect-green`：58 passed，1 个已有 Starlette TestClient 弃用警告。CONNECT 授权断言先失败后通过；调整断言换行后 Ruff check 和 format --check 均通过。

已观察失败后修复并验证的重点包括：异常监控地址或线程启动失败不阻止业务启动、损坏策略不污染业务采样、持久化时钟回退不重新开启限时 SQL、off/no 形式的 Worker 禁用状态、SQL 转义/美元标签/十六进制/位串/国别字符串字面量脱敏、查询响应一 MiB 上限、原始采样时间门禁、基础设施成功且新鲜的 scrape 门禁、未来节点联络不判健康、失败巡检保留上次成功时间、用户名轮换不能绕过 IP 限速。

### API 单元回归

```sh
NO_PROXY=localhost,127.0.0.1 no_proxy=localhost,127.0.0.1 .venv/Scripts/python.exe -m pytest tests/unit -q --basetemp=../../temp/monitor-release-api-unit
```

最新运行使用 `--basetemp=../../temp/monitor-ssh-final-api-unit`：1199 passed，17.00 秒。仅为单元套件，不代表完整 API 集成套件通过。

完整 API 套件在当前 Windows 环境中多次未取得终结结果；最后一次在临时 Selector 配置传播到子进程后仍超过 600 秒且停留于部分进度，已停止本次自建测试进程。没有改写业务测试、跳过失败用例或将未完成结果记为通过。相关日志在 `temp/monitor-api-full.log`、`temp/monitor-api-final-integration.log` 和 `temp/monitor-api-complete.log`。

### 前端和真实浏览器

在 `apps/web-monitor` 执行：

```sh
../../node_modules/.bin/tsc --noEmit -p tsconfig.json
../../node_modules/.bin/eslint .
node node_modules/vitest/vitest.mjs run
node node_modules/vite/bin/vite.js build --outDir ../../temp/monitor-web-build
```

结果：类型检查和 lint 通过，5 个测试通过，构建通过。产物放在 temp，Vite 的目录位于项目外提示是该隔离约定的结果。

`node temp/monitor-real-browser.mjs` 使用真实 Chrome、Vite 和监控 API：15 项通过，0 控制台异常，没有外部或生产请求。覆盖独立登录、无数据待核实、SQL 默认关闭、保存不发布、限时原因与风险确认、等待他人批准而非已应用、operator 不自批、未连接预期节点、未启用旅程、1440/1024 宽度和 viewer 不可发布。

结果和已查看截图：`temp/monitor-real-browser-results.json`、`temp/monitor-real-overview.png`、`temp/monitor-real-settings.png`。临时浏览器检查完成后停止本次启动的 API 和门户服务器。

### 真实隔离 PostgreSQL

使用 `monitor.probes.sample()` 和专用 `saiflow_monitor_probe` 连接重新读取实际 `monitoring.snapshot()`：同步 due=2、正常已付款未开通=1、EXHAUSTED=1，均符合自建测试数据的预期。账号默认事务只读；直接读取业务基表以及写入基表均被拒绝。

一次权限诊断函数因该账号没有业务 schema USAGE 而得到 InsufficientPrivilege，这是预期最小权限边界；改用实际受禁 SELECT/INSERT 验证，未增加权限。

### 配置和规格

- `openspec validate independent-observability --strict`：通过。
- `git diff --check`：通过。
- 监控 YAML 与工作流 YAML 可解析；`bash -n scripts/monitoring/test-release.sh` 通过。
- 已写独立 Monitoring 校验/手动 TEST 发布工作流；未实际运行该工作流。真实监控存储 smoke 已在 TEST 通过，见下文。
- `bash scripts/check-no-secrets.sh` 通过；其范围是 tracked files，不能据此宣称所有新增文件都已被该脚本检查。

## TEST 直接 SSH 发布与验收

### 授权和版本

用户在获知未发布工作流与传输阻塞后，明确提供本 TEST 主机的 root SSH 凭据并要求 SSH 部署；按 plan.md 的一次性授权裁定，仅发布独立监控，不修改 Actions 门禁，不宣称 GitHub CI 已验证本次源码，不扩大至生产或未来发布。

- 目标：38.60.156.234，SSH 11022。没有使用其他任务私钥、导出 Actions Secret、创建提交或推送。
- 部署目录：服务器 `/opt/saiflow-monitor`；Compose 项目 `saiflow-observe-test`。
- 最终内容版本：`ssh-ac645455bb7e54e7`。
- 源码 SHA-256：`ac645455bb7e54e7353fc256b9e6cb1899c7e2698373005456061952bee3b4c9`。这是 128 文件内容清单的摘要，不是 Git commit。
- 源码、build-passed 和 configs-passed 的摘要一致；实际 health 返回同一版本、status=ok、environment=test。
- 首次连接采用 TOFU，随后固定主机密钥 `SHA256:GPDl1r0ObWsuihJKpXKQyTVYJT0tovK77X6vNYlTGos`；未通过服务器控制台进行独立指纹核验。

### 真实构建与配置

在 TEST 上按不可变源码清单校验后构建：监控后端 Ruff/格式检查与 38 项测试通过（两个依赖弃用警告）；前端 ESLint、5 项测试、类型检查和生产构建通过；两个生产镜像成功构建。验证容器网络关闭且有资源限额。测试镜像只清理本次创建的独立验证标签，没有广泛 prune 或删除业务镜像、卷。

Collector 0.167.0、Prometheus promtool 和 Caddy 官方容器校验通过。实际部署发现并修正 Collector 新版本属性标签配置及 Tempo 二进制 `/tempo` 与存储挂载冲突，Tempo 使用 `/var/tempo` 的独立持久卷。启动前可用磁盘 20.13 GiB，未降低 20 GiB 检查门槛。

九个监控服务为 agent、blackbox、collector、control、loki、probes、prometheus、tempo、web；最终均 running。私有网络、监控独立存储和 CPU/内存限制已应用，无 Docker Socket。

### 数据、认证和浏览器

- 实际 `monitor.stack_check` 多次通过：Gateway、Collector、Prometheus、Loki、Tempo 真实写入与读回；私密属性过滤通过。使用监控自己的技术 smoke 事件，不代表业务请求或用户旅程已采集。
- 从实际 TEST Caddy 配置发现三个现有 TEST 客户/管理/LINE 域名，只做 Blackbox GET 入口探测，没有调用付款或业务写接口。
- 独立 admin/approver/viewer 密码、节点令牌和数据库探测口令在服务器生成；没有复用 SSH 密码。服务器 `monitor.env` 与 `login-credentials.json` 权限 0600，凭据不写入源码或验证记录。
- 只读数据库巡检函数、最小列权限与独立角色已配置；实际失败显示 TEST 已撤销默认 CONNECT，修正 SQL 显式授予当前数据库 CONNECT，并仅对巡检角色在 TEST 补授该权限。未扩大基表或业务 schema 权限。
- 实际巡检返回 12 个聚合行；默认事务只读，直接 SELECT 业务基表被拒绝。门户实际显示入口、磁盘以及 OCR 排队、同步 due/运行开关、正常付款未开通和下游 EXHAUSTED 共 8 项新鲜指标。
- 实际独立登录、Secure/HttpOnly Cookie、no-store、admin/viewer 权限、同源 CSRF 拒绝、退出失效、草稿不发布、旧 revision 冲突及全部 PromQL 表达式通过。
- 节点 test-01 正常联络，报告 v1，能力为 runtime_policy/collector；apply_status=partial，applied_version=null，未伪称业务 SDK 或存储配置完整生效。
- 最终部署的真实 Chrome 验证 13 项通过：独立登录、14 张指标卡和 8 项真实值、缺失 SDK 待核实、桌面/平板宽度、节点能力、无虚构完整回执、SQL 默认关闭、保存不发布、真实 Loki smoke 日志、旅程未启用、viewer 不可发布和退出。零 Runtime 异常、零 Network.loadingFailed；未登录 session 的预期 401 记录在控制台，未误报为零控制台错误。
- 浏览器通过临时本机 HTTPS/固定 SSH 隧道访问真实部署；只在代理内存替换测试口令标记为实际账号口令，仍经过普通认证。该测试不代表用户公共域名 TLS 已验收。
- 结果与已检查截图：`temp/monitor-deployed-browser-results.json`、`temp/monitor-deployed-overview.png`、`temp/monitor-deployed-settings.png`。

### 业务隔离和最终读回

停用仅监控 control 与 Collector 后，现有业务 API 和 PostgreSQL 健康返回 200/status=ok；随后恢复这两个监控服务并再次通过真实存储 smoke。最终比较全部业务容器 ID 与 StartedAt，均与发布前基线一致；没有重建/重启业务容器或删除业务数据。

隔离结果仅覆盖当前运行的业务镜像（不含新增 SDK hooks）；新 hooks 的失效开放另由本地回归覆盖，未冒充真实 TEST 的 hook 隔离验收。服务器保留 `business-before.txt`、`acceptance.json`、`isolation-passed.json`、`final-verified.json` 和相应构建/校验日志。

## 审查和剩余边界

本轮为作者自查，不是独立审查者的结论；不建议据此宣称全部可观测性阶段完成或直接合入完整发布成果。

1. 新 Monitoring 工作流仍在未提交的本地工作区，未在 GitHub CI 执行；shellcheck/actionlint、完整 API 集成回归仍未完成。
2. 正在运行的业务镜像未重建，HTTP/SQL 内部 SDK、Worker 进程心跳和用户旅程没有真实启用。未接入的值保持待核实；不能用 Collector 或技术 smoke 补造。
3. 界面采样间隔和保留天数属于期望值，仍需计划应用并验证，不自动重启；节点部分回执准确保留。
4. 通知真实送达、长期磁盘增长、资源压力和宿主机故障验证尚未完成；同机部署仍共享宿主机风险。
5. 组件级 SQL 风险及草稿/发布回归未单独补齐；这些路径已有后端和真实浏览器覆盖。
6. 公共 HTTPS 域名由用户转发；临时测试 TLS 不代替其验收。首个 SSH 主机密钥仍是 TOFU 信任边界。

## 实际端口与访问交接

实际 `docker compose port web 8080` 与最终健康检查确认：`127.0.0.1:18080`。只有同服务器代理或明确的隧道/私有路径可访问，不是公网 `38.60.156.234:18080`。

同服务器域名代理上游使用 `http://127.0.0.1:18080`，外层启用 HTTPS并保留原始 Host、`X-Forwarded-Proto: https`，不剥离 `/api/monitor`。独立管理员账号为 admin；口令在服务器 root 专用 `/opt/saiflow-monitor/login-credentials.json`。生产、业务 SDK 发布与任何提交/推送均不属于本次已完成范围。

> 2026-12-17 起本节由下方「跨主机迁移」取代：控制台已迁至中心主机。

## 跨主机迁移（2026-12-17，AC-FR-OBS-010-03）

用户要求 TEST 业务主机仅保留 Collector，监控存储与控制台迁到中心主机 38.60.254.45（SSH 11022），迁移后测试并交付验证；同一 SSH 授权仅用于这两台主机。

### 拓扑与版本

- 中心主机：私网 172.16.1.185，Compose 项目 `saiflow-observe-central`（control、web、Prometheus、Loki、Tempo、Blackbox、probes、接收 Collector），目录 `/opt/saiflow-monitor`，镜像版本 `ssh-882e9370156234ef`。
- 业务主机：私网 172.16.1.151，Compose 项目 `saiflow-observe-test` 只剩 Collector；日志与链路以独立 bearer 令牌推送至 172.16.1.185:4318，中心 Prometheus 经 file_sd 拉取 172.16.1.151:8889/8888。
- 中心主机构建前校验：后端 Ruff/格式与 41 项测试、前端 ESLint 与 5 项测试、两个生产镜像通过。未触碰中心主机既有 archery、mysql、redis、goinception。
- 中心主机首次连接为 TOFU，主机密钥已固定，未经控制台独立核验。

### 数据迁移

- 业务主机备份：`/opt/saiflow-monitor/backup-20261217T042226Z`（配置、control 数据、runtime、监控卷 `volumes.tar.gz` 与 `state.tar.gz`）；旧监控卷保留未删。
- 中心主机恢复后 SQLite 审计 15 条、配置版本 [1]，与源一致；Prometheus 最早样本约 12.3 小时前，历史已延续。
- 账号、节点与通知配置沿用原值；新生成接收令牌，`monitor.env`、`login-credentials.json` 权限 0600；未复用 SSH 密码。

### 端到端与验收

- `stack_check` 通过；全部抓取目标 up，含 172.16.1.151:8889/8888；中心与业务主机两路 hostmetrics 均有数据。
- 业务主机发出的日志进入中心 Loki，链路进入中心 Tempo，password 属性被剔除。
- 独立登录 admin/viewer、Secure/HttpOnly Cookie、CSRF 拒绝、退出失效、viewer 发布 403、策略 v1 且 SQL 关闭均通过。
- 8 项指标新鲜且与迁移前同集：availability 100、ocr_wait 0、ocr_queued 0、sync_due 0、payment_unactivated 0、consumption_failed 0、sync_enabled 1、disk_used 31.76（改为各主机磁盘最高使用率）。api_p95、error_rate、http_requests、ocr_enabled、ocr_heartbeat_age、collector_dropped 仍为待核实。
- 只读巡检：transaction_read_only=on，12 个聚合行。
- 真实 Chrome（本机临时隧道）：登录、运行总览真实数据、节点页显示 test-01、待核实、部分生效、需计划重启。

### 隔离与暴露

- 业务主机全部 11 个业务容器 ID 与 StartedAt 与 `business-before.txt` 一致，未重建或重启；业务主机监听仅 127.0.0.1:4318 与 172.16.1.151:8888/8889。
- DOCKER-USER 按 conntrack 原始目的地址限制：中心 4318 只允许 172.16.1.151、18080 允许 172.16.1.0/24（见端口交接），业务主机 8888/8889 只允许 172.16.1.185；由 `saiflow-monitor-firewall.service` 开机持久化。
- 跨主机探测：两台公网 IP 的 4318、8888、8889、18080、9090、3100、3200、9115、5432、13133 均关闭，仅 SSH 11022 开放。

### 剩余边界

1. 策略代理已从业务主机移除，节点显示联络待核实、部分生效；新发布的运行时策略不会下发到业务主机，直到补充跨主机代理通道。
2. Monitoring CI/发布工作流仍为单主机，未适配拆分；本次仍为 SSH 直接发布。
3. 中心主机故障时业务不受影响，但监控整体不可用；告警通知真实送达未验证。

### 端口交接

中心主机 `docker compose port web 8080` 为 `172.16.1.185:18080`；按用户要求（域名直接转发到内网 IP）不再绑定 127.0.0.1，本机回环访问返回连接失败。DOCKER-USER 规则（带 `saiflow-monitor` 注释，由 `saiflow-monitor-firewall.service` 持久化）放行 18080 给 172.16.1.0/24 内网段，4318 仍只放行 172.16.1.151。调整后实测：经 172.16.1.185:18080 登录、Secure/HttpOnly、指标与节点读取、退出失效通过；业务主机访问 172.16.1.185:18080 返回 200，访问 38.60.254.45:18080/4318 失败；8 项指标与待核实项与迁移时一致；仅重建 web 容器。转发要求：上游 `http://172.16.1.185:18080`，外层 HTTPS、保留 Host、`X-Forwarded-Proto: https`。管理员口令在中心主机 `/opt/saiflow-monitor/login-credentials.json`。

## 原生替换与官方自动插装（2026-12-18）

本节为当前交付，前述自研门户、策略代理及其验证不代表当前部署。用户先批准原生组件且不重启业务，随后明确批准“自动插装采集调用链 + 日志辅助排障 + Prometheus 指标监控”，并授权相关 TEST 业务重启；仅后一个阶段替换六个后端。

### 当前拓扑与镜像

- 源主机：172.16.1.151，`saiflow-observe-test` 仅 Collector 和只读 HAProxy Docker proxy；原自研监控服务已停止，源文件和历史数据保留。
- 中央主机：172.16.1.185，`saiflow-observe-central` 运行 Grafana 13.4.0、Prometheus 3.17.0、Collector Contrib 0.167.0、Loki 3.7.11、Tempo 2.10.11、Blackbox 0.30.0、HAProxy 3.2-alpine。原自研 web/control/probes 可逆停止，没有删除旧容器、原件或存储卷。
- Grafana 精确映射 `172.16.1.185:18080 -> 3000`；临时 18081 已关闭。源端 8888/8889 供中央拉取，中央 4318 仅授权源端访问并要求 Bearer 认证；数据库、存储和 Docker proxy 不发布公网端口。
- 保留既有 Prometheus、Loki、Tempo 命名卷；Prometheus 14 天/2 GB、Loki 14 天、Tempo 168 小时。Collector 限制 384 MiB/0.5 CPU，其故障不重启业务。
- 精确原业务镜像 ID：`sha256:d7b5ac704ed1e37e7f1829697b88698822347fe90f261200d46e17ce6b865a12`，保留标签 `saiflow-be-base:auto-20261218`。
- 官方自动插装派生镜像：`saiflow-be-auto:test-20261218`，实际 inspect ID 为 `sha256:c645d1d2e06148aa8787fbf129a36054affa1a718343fa623136808ab680f595`。只复制官方依赖清单，不带入本地业务源码或无关未提交修改。
- 官方 API/SDK/exporter 1.46.2、distro/instrumentation 0.67b2；87 个安装包兼容性检查通过，仅原 opentelemetry-api 1.45.2 升级至匹配版本，其他业务依赖保留。
- 六个服务为 `saiflow-be-api`、`saiflow-be-query-1`、`saiflow-be-query-2`、`saiflow-be-ocr`、`saiflow-be-sync`、`saiflow-be-reminders`；原启动命令仅增加官方 `opentelemetry-instrument`。均 running，RestartCount=0。

### 采集及隐私边界（FR-OBS-010..013）

- 标准 FastAPI/ASGI、SQLAlchemy、HTTPX、psycopg 自动插装；关闭旧 MONITOR 初始化和 SDK 日志导出。默认 parent-based 10% 采样，W3C 传播，span 队列 256、批量 64、2 秒调度、出口超时 1 秒，指标 30 秒导出。
- 源 Collector 仅允许六个服务和已安装官方 scope；跨度名称规范化，删除全部事件和状态消息，只保留路由模板、方法、状态、数据库类型/操作和错误类型。中央再次白名单过滤；SQL 正文/参数、URL、请求/单据正文、用户标识和异常正文不转发或持久化。
- 原业务 filelog 作为辅助排障来源，识别 app.access 的结构化 method/status；Loki 中仅保留固定安全文案与少量安全属性，不保留原始文本。未启用日志 trace-ID 自动关联，不宣称可以从每条日志自动跳转调用链。
- 官方启动自动插装覆盖通用 HTTP/DB 调用，不生成完整 Worker 作业步骤、心跳或用户旅程。容器 running 不是业务任务进展。
- Docker proxy 独立内部网络、仅 GET/HEAD 必要路径；两端实际 POST `/containers/create` 和 GET `/images/json` 均返回 403。只读 socket mount 本身不被当作阻止写操作的充分证据。
- 数据库巡检保持 LOGIN/NOINHERIT/NOBYPASSRLS、连接数 2、默认只读的 probe 角色，NOLOGIN 的 owner 仅获明确列权限和函数所需 CONNECT；无 broad table grant 或 pg_monitor。

### 最新真实验收结果

| 验证 | 最新结果 | 证据 |
| --- | --- | --- |
| 源端身份、六服务、健康与指标 | 23/23 通过 | temp/mig/auto-source-accept.json |
| 中央真实跨度、隐私、HTTP 指标与日志 | 27/27 通过 | temp/mig/auto-central-accept.json |
| 原生服务、数据源、目标、权限与监听 | 40/40 通过 | temp/mig/native-central-accept.json |
| 原生 Chrome 浏览器 | 24/24 通过，0 Runtime 异常 | temp/mig/native-browser-results.json |
| 官方 SDK 采集端不可用隔离 | 通过 | temp/mig/auto-failopen.json |
| 配置回归 | 5/5 通过 | python -m unittest discover -s scripts/tests -p 'test_*.py' -v |

- 最新源端健康请求与保留的 API/两个 query 真正 HTTP/DB 请求均返回 200。验收使用 sampled traceparent 使真实请求可确定读回，不发送伪造 span，不修改业务数据。
- Tempo 的三条已读回真实链路分别为 `091a07fb293c40d8ad453b8cb927cbec`、`ee2e57cade6d4f9b87b69ac6dbd8f376`、`2fa88e762cfb4f8cab126b4251da3ed0`，含 6/5/5 个官方跨度；API HTTP 父跨度关联两个 Database operation，时序为正。真实 query-string 隐私标记未出现在链路或指标中。
- 实际指标为 `http_server_request_duration_bucket/count/sum`、`http_server_active_requests`、响应体大小直方图；Prometheus 读到三个服务的真实 HTTP 指标，P95 使用该实际名称。没有生成缺失值的零填充。
- 九个活跃 Prometheus targets 全部 up：两端 runtime、两端 Collector、三个恢复自原配置的真实 TEST HTTPS 入口、Prometheus、Grafana。不存在的测试指标仍为空；两个 host_ip 均出现。
- 业务巡检仅一条新鲜采样时间，年龄小于 120 秒；OCR 精确四个状态，历史 FAILED=4、最近 15 分钟失败=0。原生 OCR 历史失败规则实际 firing，不把历史失败误称为刚发生的新错误。
- 三个原生数据源健康，七个中文仪表板和十一条 Grafana-managed rules 已加载。浏览器实际登录、渲染数据、切换两台主机/5 分钟范围、显示未接入主机的业务无数据、读取 Loki、打开 Tempo Explore 真链路和展开真实 firing 规则均通过。
- 已查看截图 temp/mig/native-saiflow-overview.png、native-tempo-trace.png、native-alerts.png。首次截图早于数据渲染及收起的告警组不作为通过证据；最终检查等待实际值并展开原生组。
- 实际 hostmetrics CPU time 为各 CPU 累加计数；修正 CPU/I/O wait 为相对于全部 CPU 时间的比例，避免负百分比，并将 stat reduceOptions.values 改为 false，只显示各系列最新值。回归先失败后通过，Grafana 两类 provisioning reload 均 200；没有重建任何容器。
- 源端五个非授权容器（前端三项、Caddy、PostgreSQL）与中央四个管理工具的 ID、StartedAt、RestartCount 和状态保持原基线。原生运行组件最终均 RestartCount=0；最近 Collector 日志无 error。
- 隔离故障测试使用相同派生镜像、network=none、真实 health router，故意将 engine 设为 None 并仅提供隔离版本设置：插装开/关均返回完全相同的 503 degraded JSON；官方 TracerProvider/自动插装确实生效且出口连接失败已观察到，插装后响应约 28 ms。它证明该真实路由的隔离失败开放，不冒充全业务或线上断网压力测试。
- 两端官方 Collector validate、merged Compose、依赖检查、native provisioning 与既有 Prometheus/HAProxy 校验通过；最终 OpenSpec strict 和 git diff --check 通过。没有执行 GitHub CI、提交、推送、生产发布或数据库迁移；旧完整 API 集成套件的未完成状态不被改写为通过。

### 自查、裁定与剩余边界

本轮执行配置的单独作者自查，不是独立 reviewer 结论。对有界异步出口、官方 scope、白名单隐私、无数据语义、Docker ACL、最小数据库权限、资源/保留限制、精确重建范围与原生 UI 分别复核；已修正上述 CPU 和 stat 发现。

- Ruling: 派生精确运行的 TEST 镜像而不复制工作区源码，避免把其他未提交业务改动带入重启；后续正常业务镜像升级需要重新派生并带上 business-telemetry.yaml，当前 SSH 发布不代表 CI 已自动集成。
- Ruling: 日志保持辅助证据，不追加业务 formatter 或手动 Worker 跨度。现有 formatter 只有 request_id，自动日志 trace-ID 关联仍缺失；这是保持本轮低侵入范围的明确代价，不伪造关联。
- 通知渠道真实送达未配置或验证，需在原生 Grafana Alerting 配置；用户旅程、Worker 作业生命周期、长期资源压力/磁盘增长/整机故障与生产均未验收。
- 外部域名与 HTTPS 由用户转发；私网 HTTP 验收不等于公共 TLS 验收。建议轮换两台 TEST 主机的 root SSH 密码。

### 回滚与当前访问交接

- 源端自动插装前备份 `/opt/saiflow-monitor/auto-backup-20261218T072752Z`；中央 `/opt/saiflow-monitor/auto-backup-20261218T072659Z`。各端 auto-backup-path.txt 指向上述备份，protected-containers.json 保存原 ID、命令、镜像和状态。
- 原生替换前备份分别为 source native-backup-20261218T065542Z、central native-backup-20261218T065547Z；原自研服务保留但不属于自动插装回滚的默认恢复目标。
- 源端回滚时从备份 original-compose-files.json 的四个原 Compose 文件构造命令，保持 `--project-directory /opt/saiflow --env-file /opt/saiflow/.env`，不加载 business-telemetry.yaml，只对六个后端执行 `up -d --no-deps --force-recreate --pull never`。原镜像保留精确 tag/ID；回滚前核对镜像解析是否仍为该 ID，不使用最新镜像或扩大重建范围。
- 将两端备份中的 Collector 配置与中央仪表板恢复，只重建各自 Collector，并 reload Grafana provisioning。检查健康与原保护身份；不 down -v、不 remove-orphans、不删除命名卷，不回滚业务数据库或执行业务重试。
- 当前上游是 `http://172.16.1.185:18080`，原生 Grafana 用户名 `monitor-admin`；随机独立密码仅在中央 `/opt/saiflow-monitor/grafana-credentials.json`，实测权限 0600，不写入源码或本记录。
- 临时浏览器/SSH 隧道与原型预览已停止；本机临时 SSH 密码文件和本次口令写入脚本已删除，9 个本次浏览器测试配置目录已清理，并确认口令文件不再存在。最后再次运行配置回归为 5/5 通过，OpenSpec strict 与 git diff --check 通过。保留正式配置、回滚备份和必要验证输出。

## 服务图配置补齐（2026-12-18，已部署并验收）

用户在看到 Tempo Explore 的 `No service graph datasource selected` 后明确要求实施上述配置。对应 FR-OBS-002/004/010/012、AC-FR-OBS-004-03；本节为增量验证，不把前一阶段的已通过记录当作服务图验收。

### 已完成的本地配置

- Grafana 原 Tempo provisioning 条目新增 `jsonData.serviceMap.datasourceUid=saiflow-prometheus`，关联现有数据源，不创建替代数据源或改变只读管理边界。
- Tempo 仅启用 `service-graphs` processor：2 workers、最多 1000 个待配对边、10 秒等待、最多 10000 个活跃指标系列；不增加业务维度。WAL 使用现有卷内 `/var/tempo/generator`，每 30 秒向内部 `http://prometheus:9090/api/v1/write` 写入；出口 5 秒超时、队列容量 1000、最多 2 shards。
- 对照官方 v2.10.11 servicegraphs/config.go，发现其默认数据库识别列表没有 `db.system.name`，因此显式配置 `database_name_attributes` 和 `peer_attributes` 为 `db.system.name` / `db.system`。不恢复数据库地址、名称、SQL 正文或任何敏感属性。
- Prometheus 增加 `--web.enable-remote-write-receiver`，不增加主机端口映射或 host network；原命名卷、14 天/2 GB 保留限制及 Grafana 私网 18080 映射保持不变。业务、源/中央 Collector 和自动插装采样配置未改动。

### 本地验证证据

- 新增 `test_service_graph_uses_existing_prometheus_datasource`、`test_service_graph_generation_is_bounded_and_persistent`、`test_service_graph_remote_write_has_no_public_listener`；首次全套运行原有 5 项通过、新增 3 项按预期 FAIL，分别暴露未关联数据源、未启用生成器和未开启接收端。
- 补齐配置后执行 `python -m unittest discover -s scripts/tests -p 'test_*.py' -v`，8/8 通过；OpenSpec strict 与 `git diff --check` 通过。这些测试为配置结构回归，不代替真实服务图验收。
- 从官方 Grafana Tempo v2.10.11 release 下载 Windows 校验程序，核对官方 SHA256SUMS 后运行 `tempo.exe -config.file=<本地 tempo.yaml> -config.verify=true`，exit 0、stdout/stderr 均为空，未启动服务器。证据为 `temp/mig/service-graph-config-verify.json`。第一次省略 `=true` 被命令参数解析拒绝；修正参数后成功，没有因此改动配置或跳过校验。
- 本次为作者配置自查，非独立 reviewer 审查；没有创建提交、推送或修改生产。

### 首次部署尝试的凭据阻塞（历史记录，现已解除）

- 上一阶段按约定已删除本机临时 SSH 密码文件，本机没有 SSH agent。使用已固定中央主机 host key、BatchMode 和公钥认证连接 `38.60.254.45:11022`，明确返回 `Permission denied (publickey,password)`；没有取消主机校验或尝试其他任务的私钥、口令。
- 该次尝试没有上传配置、重启中央监控组件或业务，部署和真实服务图验收保持待完成状态。用户随后重新提供中央主机的有效凭据，以下增量部署才实际执行。

### 已授权的中央部署与保护验证

- 2026-12-18 使用用户重新提供的凭据与已固定 host key 成功登录；先备份当前三项配置及容器/端口/卷基线到 `/opt/saiflow-monitor/service-graph-backup-20261218T112249Z`。目录为 0700，基线记录为 0600，不含明文环境变量。
- 上传内容仅为 Tempo、中央 Compose 和原 datasource provisioning。校验确认 Compose 只多一个 remote-write flag，原 trace storage 前缀完全保留，原 datasource 条目只增加 serviceMap。
- 首次 Compose 校验使用旧 `monitor.env`，因缺少 Grafana 原生管理员变量被拒绝，尚未应用配置；核对变量名后使用既有 `native.env`，未输出变量值、未修改环境文件。实际 Tempo 2.10.11 镜像 `-config.verify=true` 与运行中 Prometheus `promtool check config` 均 exit 0；Compose 私网映射校验通过。
- 执行 `docker compose --project-directory /opt/saiflow-monitor --env-file /opt/saiflow-monitor/native.env -f /opt/saiflow-monitor/compose-central.yaml up -d --no-deps --pull never --force-recreate prometheus tempo`，仅替换这两个中央容器。POST Grafana `/api/admin/provisioning/datasources/reload` 返回 200，读回 `saiflow-tempo.jsonData.serviceMap.datasourceUid=saiflow-prometheus`；Prometheus、Tempo、Loki datasource health 均为 OK。
- 部署后和最终保护检查均确认：其余 9 个中央运行容器 ID 不变，18 项保护配置 SHA256 不变，原命名卷和全部原端口映射不变，监控容器 restart count 全为 0，9 个 Prometheus target 全部 up。源 Collector、中央 Collector、业务容器、数据库、Archery 及其依赖未操作；Grafana 仍为 `172.16.1.185:18080`，凭据文件仍为 0600。
- Compose 提示旧已停止服务为 orphan，没有执行 remove-orphans。Tempo 启动日志包含旧 WAL 缺少 meta.json 的自动恢复警告；未手动清理存储，随后 Tempo ready、真实新跨度和图指标均通过，本次没有据此宣称全部历史块完整性已验证。
- 最终单次资源快照：Tempo 约 89.32 MiB/384 MiB、CPU 0.47%；Prometheus 约 74.46 MiB/384 MiB、CPU 0.46%。这不是长期负载结论。

### 真实信号和原生浏览器验收

- 发出三个真实只读 `/api/v1/health` 请求，均返回 200；使用正常 W3C sampled parent 使验收请求可追踪，没有伪造 OTLP span、业务写入或改变默认采样配置。三个新 trace 均含 `HTTP /api/v1/health` 和 `Database operation`；首次图指标为空后，在新跨度收集周期内读取到真实 `traces_service_graph_request_total`。
- 最终观察到 API、OCR、sync、query-1、query-2 指向 `postgresql` 的五条真实数据库依赖边，以及 Tempo 自动生成的两条 `user` virtual_node 边。`user` 是缺失已插装上游时的通用虚拟节点，不代表真实用户身份、用户旅程或人为构造的用户埋点。数据库节点按产品类型聚合，不代表五个独立数据库实例。
- 使用真实 Chrome、独立 Grafana 账号和 TCP SSH 隧道验证原生 Explore，最终 13/13 检查通过、0 Runtime exception、原生 query 请求均返回 200。Service Graph 不再出现缺少 datasource 提示，实际 SVG 的 API/OCR→PostgreSQL edge 和服务节点已渲染；选择无指标的历史时间段显示“没有数据”，没有虚构边。
- 七个原生 dashboard UID 均存在，已有额外用户创建的“新建仪表板”未删除；11 条原 provisioned alert rule 保留，原 overview 页面仍能渲染。验收脚本初次把单选控件当作 button、假定总 dashboard 数仍为 7、只匹配英文 No data，分别被实际 DOM/API/中文界面证据纠正；没有为使验收通过修改产品数据或界面。
- 临时证据：`temp/mig/service-graph-deploy.log`、`service-graph-signals.json`、`service-graph-final.log`、`service-graph-browser-results.json`、`service-graph-native.png`、`service-graph-cleanup.json`。截图已通过 Read 目视检查，不是 HTML 原型。
- 最终本地全套 `python -m unittest discover -s scripts/tests -p 'test_*.py' -v` 为 8/8，通过 OpenSpec strict 与 `git diff --check`。配置最终检查为作者自查，非独立 reviewer；没有提交、推送或生产操作。
- 已删除本任务临时 SSH 密码文件、凭据读取脚本及 Chrome profile；测试 Chrome/隧道均由 harness 在 finally 关闭。服务器上的正式 Grafana 凭据文件保留，不在本记录中披露。

### 边界与回滚

- 服务图只覆盖启用后接收且满足边识别条件的安全跨度，不自动补算历史，不保证展示全部外部依赖；默认 10% parent-based 采样仍不等同全量流量，带 sampled parent 的验收请求也不应作为代表性流量。全量 HTTP 指标继续使用已有 SDK histogram；图中的速率是采样跨度速率。SQL 正文、参数、数据库地址/名称、请求正文及身份字段仍未开启。
- 回滚时从上述备份恢复 `compose-central.yaml`、`tempo.yaml`、`grafana-provisioning/datasources/saiflow.yaml`，使用同一 `native.env` 和 project directory，仅执行上述两个服务的 up，再 POST reload datasource provisioning 并核对数据源健康和保护基线。保留 Tempo/Prometheus/Grafana 全部卷及原历史指标，不 down -v、不删除卷、不操作业务容器或数据库。

## OCR 脱敏失败日志（2026-12-21，TEST，FR-OCR-021 / AC-FR-OBS-012-01）

- TEST 应用版本 `9d7b048234c9d4d6e27de811d7e4f7265d19fffb` 已通过 CI 自动发布、三站健康检查与服务器版本核对；OCR 保留自动插装。失败消息只记录引擎、白名单错误码和下一步动作（`retry`、`switch`、`stop`），不更改业务重试，也不记录文件名或单据内容。
- 使用官方 Collector 0.167.0 在隔离网络校验两份完整候选配置；只部署中心 `filter/safe-log` 与 TEST 源 `transform/safe-log`，先中心再源。两端健康检查均为 200，检查窗口内没有 Collector ERROR。原容器、卷、端口和其他配置保持不变，源日志读取偏移卷保留；仅两个 Collector 被重建。
- Grafana/Loki 数据源健康为 OK，实际查询返回最多 100 条上线后真实 TEST 脱敏访问日志。查询 `{deployment_environment_name="test", service_name="saiflow-be-ocr"} |= "OCR engine failure"` 成功，但未返回上线后的真实 OCR 失败样本；未触发计费 OCR、注入合成日志或部署生产。
- 回滚备份：中心 `/opt/saiflow-monitor/ocr-log-backup-20261221T100748Z`，TEST 源 `/opt/saiflow-monitor/ocr-log-backup-20261221T100830Z`。需要回滚时先恢复源 `collector-node.yaml` 并仅重建源 Collector，再恢复中心 `collector-central.yaml` 并仅重建中心 Collector；沿用各自 `native.env` 与 Compose，不移除卷或其他容器。
