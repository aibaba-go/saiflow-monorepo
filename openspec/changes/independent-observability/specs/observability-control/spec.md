# Spec Delta

## Purpose
使用现成 Grafana 和 Prometheus 提供独立、真实、可操作的监控，不自研监控后台。

## ADDED Requirements

### Requirement: FR-OBS-001 独立认证和授权
Grafana SHALL 使用独立持久化账号、原生安全登录和 Viewer/Editor/Admin 权限，关闭匿名访问和公开注册，不依赖业务认证或数据库；凭据 SHALL 不写入仓库或日志。

#### Scenario: AC-FR-OBS-001-01 查看权限不能写入
- **WHEN** Viewer 尝试修改仪表盘或告警
- **THEN** 原生权限拒绝修改，业务数据不变

#### Scenario: AC-FR-OBS-001-02 认证隔离
- **WHEN** 业务数据库不可用
- **THEN** 有效 Grafana 账号仍可登录，数据库相关信号显示无数据或错误

### Requirement: FR-OBS-002 原生配置管理边界
仪表盘、数据源和告警 SHALL 使用 Grafana 原生 provisioning；采集配置 SHALL 使用版本化文件、官方校验、备份与显式监控服务更新，不提供自研草稿/批准/回执 API，不自动重启业务。界面 SHALL 明确 provisioning 规则编辑的原生限制及 Collector 配置不由 Grafana 通用开关控制。

#### Scenario: AC-FR-OBS-002-01 配置校验和回滚
- **WHEN** 配置校验失败或需要回滚
- **THEN** 不替换有效配置，使用保留的配置及卷恢复监控，不重启业务容器

### Requirement: FR-OBS-003 SQL 安全配置
本次 SQL 正文 SHALL 保持关闭，Collector SHALL 丢弃 db.query.text 等语句属性，绑定参数、凭据、请求正文和单据正文 SHALL 永不采集。SQL 正文的后续启用 SHALL 另经独立批准；限时模式要求服务范围、原因和风险确认，最长 60 分钟，申请者不能自批。本次 SHALL NOT 提供虚假的 SQL 开关或批准状态。

#### Scenario: AC-FR-OBS-003-01 无授权不采集
- **WHEN** 原始遥测包含 SQL 或认证属性
- **THEN** 入库前删除这些字段，界面说明 SQL 正文未启用

### Requirement: FR-OBS-004 真实 Grafana 展示
Grafana SHALL 提供中文总览、主机和 IP、容器、入口、数据库、业务进展、监控自身仪表盘和原生日志/链路 Explore。数据 SHALL 来自真实 Prometheus/Loki/Tempo，无数据、错误、零值和不适用分开，不用 `or vector(0)` 掩盖缺失。用户旅程和未插桩链路 SHALL 明确未启用。日志展示 SHALL 不泄露正文、认证信息或签名 URL。服务图 SHALL 关联真实 Prometheus 数据源，由 Tempo 对新接收的安全跨度生成有界、低基数的依赖指标；不扩大敏感字段采集、不回填虚构历史，也不把采样请求计数当作全量流量。

#### Scenario: AC-FR-OBS-004-01 无数据不伪装健康
- **WHEN** 采集过期、来源失联或指标从未上报
- **THEN** 显示原生 No data/Error 或未接入，不显示虚构的正常状态

#### Scenario: AC-FR-OBS-004-02 日志和来源
- **WHEN** 查看主机或按服务查询日志
- **THEN** 展示真实 host_ip、service_name 和时间，未连接链路不展示模拟 waterfall

#### Scenario: AC-FR-OBS-004-03 原生服务图
- **WHEN** 新的真实关联跨度进入 Tempo，服务图指标已写入内部 Prometheus
- **THEN** Tempo Explore 不再提示未选择服务图数据源，并展示实际观测到的服务或数据库依赖；无数据时保持 No data，不虚构边或全量请求计数

### Requirement: FR-OBS-005 原生告警与通知隔离
Grafana SHALL 使用原生告警规则、活动告警、静默和通知渠道；规则区分持续超限和无数据，确认或静默 SHALL NOT 等同恢复。未配置真实通知渠道 SHALL 明确未配置，不声称通知送达，不改变业务。

#### Scenario: AC-FR-OBS-005-01 真实规则和静默
- **WHEN** 持续条件满足或用户创建静默
- **THEN** 原生告警呈现对应状态，静默不修改实际指标或业务任务

#### Scenario: AC-FR-OBS-005-02 无数据和未配置通知
- **WHEN** 数据源失联或通知接收人尚未配置
- **THEN** 告警不把无数据视为正常恢复，界面提示通知未配置
