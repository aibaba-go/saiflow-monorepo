# Spec Delta

## Purpose
使用现成 Collector 和标准组件独立采集真实主机、容器、日志及业务聚合，不使监控成为业务依赖。

## ADDED Requirements

### Requirement: FR-OBS-010 独立部署和故障隔离
监控 SHALL 使用独立 Compose 项目和存储，配置 CPU、内存、日志和保留上限；业务 SHALL NOT 依赖监控启动或健康。业务数据库、遥测存储和 Docker 接口 SHALL NOT 公网发布。Collector SHALL 不挂载 Docker Socket；如需要 Docker API，标准代理 SHALL 只允许必要 GET 路径，隔离在采集专用网络，无发布端口。

#### Scenario: AC-FR-OBS-010-01 监控故障不影响业务
- **WHEN** 监控不可用
- **THEN** 业务处理保持原规则，不执行自动重启、重试、退款或开通

#### Scenario: AC-FR-OBS-010-02 双主机 TEST 部署
- **WHEN** 使用已授权 SSH 发布监控
- **THEN** 源主机只运行采集组件，中心运行存储与 Grafana；入口为私网 172.16.1.185:18080，私网采集端口限制对端，原卷和旧系统资料保留；仅明确授权的 TEST 后端进程可为自动插装重建，原镜像和配置可回滚；未授权容器 ID、启动时间、重启次数均不改变，生产与其他基础设施不变

### Requirement: FR-OBS-011 Collector 原生接入
每主机 SHALL 使用原生 hostmetrics 和需要的 receiver/exporter，Prometheus SHALL 通过预期节点清单持续拉取。容器日志 SHALL 动态发现以适应容器替换，固定低基数服务标签；OTLP 跨主机 SHALL 独立鉴权且队列有界。官方校验成功 SHALL 不等同于数据已接入，展示必须依据实际 scrape 和时间。

#### Scenario: AC-FR-OBS-011-01 错误和缺失
- **WHEN** 节点未上线、鉴权失败或动态接收器配置无效
- **THEN** 保留预期节点并呈现失败/无数据，不报告已生效或虚构信号

### Requirement: FR-OBS-012 非侵入与隐私边界
本次 SHALL 使用官方 OpenTelemetry Python 自动插装 SDK 和启动命令采集框架支持的 HTTP、客户端和数据库调用链及指标，不手写监控后台或业务埋点；为此 MAY 重建已授权的 TEST 后端进程，保持业务代码和规则不变，并保留原镜像/启动配置回滚。旧自研遥测 SHALL 不同时初始化。SDK 出口 SHALL 异步有界、短超时，监控失联不阻止业务处理。现有可安全识别的访问日志、错误类别和遥测 MAY 接入；无法可靠过滤的原始日志 SHALL 丢弃。源 Collector SHALL 在转发/持久化前移除 SQL 正文、参数、用户标识、请求/单据正文、URL、异常正文及敏感跨度名称；保留安全路由、方法、状态、数据库类型和 trace/span 关联。未实际产生的 Worker 业务跨度、业务心跳和用户旅程 SHALL 明确未接入，容器运行不等同处理进展。

#### Scenario: AC-FR-OBS-012-03 官方自动插装真实接入
- **WHEN** 已授权 TEST 服务由官方自动插装命令启动并处理真实 HTTP/数据库请求
- **THEN** Grafana 通过 Tempo 查询真实关联跨度，Prometheus 查询标准 HTTP 指标；不生成模拟旅程或重复自研跨度

#### Scenario: AC-FR-OBS-012-04 监控失联与隐私
- **WHEN** Collector 不可达，或请求、异常、SQL 含敏感数据
- **THEN** 业务响应遵循原契约；源 Collector 白名单过滤后才转发，保留的跨度名称、属性、状态和事件均不含原始正文或参数

#### Scenario: AC-FR-OBS-012-01 敏感日志
- **WHEN** 日志包含凭据、完整请求 URL、正文或不能确定安全的文本
- **THEN** 只保留经白名单构造的安全字段或丢弃，不转发原始文本

#### Scenario: AC-FR-OBS-012-02 无埋点不造数
- **WHEN** 请求耗时、Worker 心跳或真实旅程事件未上报
- **THEN** 明确 No data/未启用，不用容器在线替代或构造模拟计数

### Requirement: FR-OBS-013 只读业务进展巡检
原生 sqlquery receiver SHALL 用专用最小权限角色执行聚合函数，限两条连接、30 秒采集、2 秒超时和只读事务，不读取业务正文或修改业务行。聚合 SHALL 覆盖 OCR 队列、历史失败和最近失败、可执行同步积压、正常已付款未开通及下游消费状态，保持既有同步排除条件。数据库指标 SHALL 仅安全计数，不采集查询文本。

#### Scenario: AC-FR-OBS-013-01 正确业务语义
- **WHEN** 存在未来重试、停用规则/目标、PURGE 阻塞或历史失败
- **THEN** 可执行积压遵循真实谓词，历史失败和最近窗口分别显示；窗口归零不表示历史任务已恢复

#### Scenario: AC-FR-OBS-013-02 超时和新鲜度
- **WHEN** 聚合超时或数据库不可用
- **THEN** 失败和最后采集时间可观测，过期样本不当作零值或恢复，不重试或写入业务
