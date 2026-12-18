# Proposal

## Why
SaiFlow 需要独立监控以发现主机、容器、入口和业务积压问题。负责人于 2026-12-18 否定自研监控产品，确认现成 Prometheus、Grafana、Collector 方案和交互原型，授权直接 TEST 部署；随后明确改为自动插装采集调用链、日志辅助排障和 Prometheus 指标，并允许相关 TEST 业务服务重启。

## What Changes
- Grafana 原生独立账号、中文仪表盘、Explore、告警和通知管理取代自研门户与控制服务；不新增监控后台代码。
- Prometheus 拉取每主机 Collector 指标；复用既有 Prometheus、Loki、Tempo 存储与 Blackbox Exporter。
- Collector 原生 hostmetrics、docker_stats、动态 filelog 和 sqlquery 接收器采集真实信号。标准 HAProxy 仅允许 Docker 必要 GET 接口，Collector 不挂载 Docker Socket。
- 采集配置采用版本化文件、官方校验和显式监控组件部署；Grafana 不冒充通用 Collector 配置控制台。
- 专用数据库角色只执行限时聚合函数，不读取业务正文。SQL 正文和绑定参数保持关闭。
- 中心仅私网监听 172.16.1.185:18080，交付验证端口；保留旧数据及回滚配置。

## Capabilities
### New Capabilities
- `observability-control`: Grafana 独立认证、真实展示、原生告警及文件配置管理边界。
- `observability-signals`: 隔离采集、动态容器日志、只读汇总、隐私和缺失信号边界。
### Modified Capabilities
无。业务认证、OCR、支付、同步及自动发布契约不变。

## Impact
修改 `scripts/monitoring/` 和本 change。不新建业务应用代码；既有 `apps/web-monitor/`、`services/monitor/` 不再部署，源码和历史资料保留，不擅自删除未提交工作。监控独立 Compose 有资源上限，数据库和遥测存储无公网端口。依据 NFR-PERF-009、NFR-SEC-003/005/007、NFR-REL-001/003、FR-PLAT-005。

## Non-goals
不部署生产，不实施业务高可用迁移或自动修复，不改变业务规则，不启用 SQL 正文和参数，不新增手写业务/用户旅程埋点。只为官方自动插装派生当前 TEST 镜像并重建相关后端进程，保留原镜像和配置用于回滚；前端、数据库及其他基础设施不变。没有实际产生的 Worker 业务跨度和用户旅程仍明确未接入。历史自研系统验证见 verification.md，不作为本次现成组件交付证明。
