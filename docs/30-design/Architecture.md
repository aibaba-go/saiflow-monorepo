---
doc_id: DES-001
title: "SaiFlow — 系统架构"
type: design
status: active
version: 3.19.0
updated: 2026-12-24
owner: Product Engineering
source: "PRD-001 v3.3 §3.1, §3.2, §4, §4.9, §5; ADR-008"
related: [DM-FormDocument, DM-ExtractionPayload, DM-OcrJob, OCR-Pipeline, API-Spec, NFR-SEC, ADR-006, ADR-008, ADR-012]
doc_source: manual
---

# SaiFlow — 系统架构

> SaiFlow v3 目标架构（原则层）。三个入口（LINE 小程序、web-pc 企业版、web-pc admin 后台）调用同一个后端 API；全部服务与 PostgreSQL 以 Docker Compose 运行在一台 VPS 上；后端在服务端调用 OCR 引擎（首选/备用）与大模型；原件等对象存私有 GCS，表单数据与系统数据都存 PostgreSQL（`adr/ADR-008-vps-docker-hosting.md`）。本文件不记录实现细节、测试与发布记录；v2 的实现细节见 git tag `legacy-v1` 中的版本。

## 0. 技术基线

> 只列技术选型。具体版本号以各配置文件为唯一来源（`services/api/pyproject.toml`、根 `package.json` 与各应用 `package.json`、各 `Dockerfile`）；目录与约定见 STD-005、STD-006。

| 层级 | 技术选择 |
|------|----------|
| 后端 | Python + FastAPI |
| web-pc 企业版 | React + TypeScript + Ant Design（`apps/web-pc`），主题按 STD-008（ADR-010） |
| web-pc admin 后台 | React + TypeScript + Ant Design（`apps/web-admin`，独立应用），主色与字体按 STD-008 |
| LINE 小程序 | React + TypeScript + Tailwind CSS + shadcn/ui（ADR-010，界面按 STD-008），运行于 LINE LIFF；路由用 hash，会话用应用 Cookie，LIFF 只用于取得 LINE 身份令牌与分享邀请；当前租户与界面语言只存在本机（B-5a） |
| 运行平台 | LightNode VPS（曼谷机房），Docker Compose |
| 入口 | Caddy 反向代理（自动 HTTPS） |
| 数据库 | PostgreSQL（Docker 容器）：系统数据与表单数据；识别结果用 jsonb |
| 对象存储 | 私有 Google Cloud Storage Bucket（签名 URL 下载） |
| 密钥 | 服务器上的环境变量文件（仅管理员可读）；部署用值在 GitHub Secrets |
| 镜像与部署 | GHCR；GitHub Actions 经 SSH 部署：`develop` 在 CI 通过后自动部署 test，生产只从 `release` 手动部署（`branch-deploy-flow`） |
| 身份与消息入口 | LINE Login、LINE LIFF、LINE Official Account |
| OCR 引擎 | TextIn、Google Document AI OCR（asia-southeast1 处理器；首选/备用，可配置） |
| 大模型 | 可配置的大模型服务（地址与 AppKey 由平台 admin 配置） |

## Stripe 自动续费边界

在线购买由服务器创建租户绑定 Customer 的月／年订阅 Checkout，持久化唯一尝试后再联网。外部续费关系、账单与本地权益分离；只有核对成功的已付账单实际服务周期发放权益，旧权益保留不叠加，续费失败无额外宽限期。客户门户仅允许周期末取消并保留已付覆盖；普通历史 GET 不修改权益，返回标记走授权 POST 同步。租户级阻断、锁顺序、通知持久化及历史一次性付款边界见 [ADR-015](adr/ADR-015-stripe-recurring-subscriptions.md)。

## 1. 架构原则

1. **低成本、少组件** — 一台 VPS 上用 Docker Compose 运行全部服务与数据库；只保留 GCS 与 OCR、大模型等必要的外部服务。
2. **关注点分离** — 入口、后端 API、外部 OCR 与大模型、表单数据、系统数据和对象数据边界明确。
3. **单一数据库** — 表单数据与系统数据都存 PostgreSQL；只有识别结果（OCR 原始 JSON、结构化 JSON）用 jsonb，状态、版本与记录用普通字段（ADR-008）。
4. **Human-in-the-loop** — 识别结果在成为正式业务数据前始终经过可审计的确认与（按配置的）复核。
5. **隐私保护设计** — 私有 Bucket 与签名 URL、最小权限服务账号、HTTPS、数据库不对公网开放、仅追加的操作日志；外部服务只由服务端调用。
6. **配置优于硬编码** — 数据库连接、Bucket、OCR 引擎与切换参数、大模型、阈值和允许来源均为配置。

## 2. 组件概览

```mermaid
graph TB
    Mini["LINE 小程序<br/>（LIFF）"]
    Ent["web-pc 企业版"]
    Admin["web-pc admin 后台"]
    OA["LINE OA<br/>（register 菜单）"]

    Caddy["Caddy<br/>HTTPS 入口"]
    API["后端 API<br/>容器"]
    WORKER["识别服务<br/>容器"]

    OCR1["OCR 首选引擎"]
    OCR2["OCR 备用引擎"]
    LLM["大模型"]

    PG["PostgreSQL<br/>表单数据与系统数据"]
    GCS["私有 GCS<br/>对象"]
    BAK["GCS 备份桶"]

    OA --> Mini
    Mini --> Caddy
    Ent --> Caddy
    Admin --> Caddy
    Caddy --> API
    WORKER --> OCR1
    WORKER -. 切换 .-> OCR2
    WORKER --> LLM
    API --> PG
    API --> GCS
    WORKER --> PG
    WORKER --> GCS
    PG -. 每日备份 .-> BAK
```

## 3. 组件与职责映射

| 组件 | 职责 | 相关 PRD 章节 |
|------|------|---------------|
| LINE 小程序 | 游客试用、上传、核验、确认、管理操作（成员与角色、复核）；只读已发布运营报表（同配置全宽单列、期间覆盖、手动刷新与聚合 CSV） | §3.1、§4.1、§4.3、§4.9 |
| web-pc 企业版 | 管理层浏览本租户结构化数据；文档格式模板管理与报表网格设计/发布/只读查看；管理操作（个人资料、租户切换、建组织申请、组织资料与成员、邀请链接与二维码、角色、owner 转让与退出、企业认证、套餐与续费申请、通知中心）；界面英语（默认）/泰语/中文；只用 LINE 网页登录（授权码方式，前端校验随机 `state`，回调地址 `/login`），没有游客与注册，未注册用户引导到小程序；history 路由，Cookie 会话，会话失效时回登录页并在登录后回到原页面 | §4.9 |
| web-pc admin 后台 | 平台运营：组织申请审批与停用、企业认证审核、续费与开通申请审批、套餐档位、价格与有效期、免费额度与成员人数上限、OCR 引擎与大模型配置、查询用户、查看操作日志、修改本人口令、模板配置与授权、组织报表配置与明确标识的合成预览（不读取客户真实统计）；界面中文（默认）/英文，history 路由，Cookie 会话，会话失效时回登录页并在登录后回到原页面 | §4.6、§4.9 |
| 后端 API | 认证与会话、租户隔离与权限点校验、上传编排、建立识别任务（预占扫描次数）、表单状态流转、导出（代为读取私有 GCS 中的文件，LINE 内下载用 60 秒下载凭证）、计量与到期判断、用量提醒与到期提醒（站内通知、LINE OA 消息、邮件；Intermediate / Advance 另加短信）、操作日志 | §3–§4 |
| 识别服务（`saiflow-be-ocr`） | 与后端 API 共用代码与数据库的独立进程：按顺序处理排队的识别任务（读原件、调用 OCR 引擎并按两层规则切换、保存原始识别载荷、结算或退还扫描次数），再做大模型模板匹配与结构化转换；重启时恢复或结束中断的任务；清理过期的上传。不对外开放端口 | §3.2、§4.2 |
| 结果同步服务（`saiflow-be-sync`） | 独立串行进程，将确认 / 终审通过的模板结果写入同一 PostgreSQL 服务中的多个独立同步库；平台 admin 配置字段映射或受控 SQL，目标表预建；目标事务先提交，再登记业务同步状态，失败幂等重试，不调用 OCR / 大模型 | FR-ENTRY-010/011 |
| OCR 引擎（首选/备用） | 对单据图像执行 OCR，返回原始 JSON | §3.2、§4.2、§4.6 |
| 大模型 | 模板匹配；按模板结构化转换并给出字段置信度 | §3.2、§4.2 |
| Caddy | HTTPS 入口；按域名或路径转发到前端与后端容器；另经本环境专用内网转发 Archery 与自研 Monitor 监控服务的入口 | ADR-008、ADR-012 |
| PostgreSQL | 表单数据：原始识别载荷与结构化结果（jsonb）、单据的版本、状态、核验与复核记录；系统数据：用户与身份、租户与成员、角色、套餐与订阅、申请、通知、文件元数据、识别任务、模板、系统参数、操作日志、admin 账号 | ADR-008 |
| 私有 GCS | 原件、导入与导出文件、头像等对象；单独的数据库备份桶 | §4.4、ADR-008 |
| 服务器环境变量文件 | 数据库口令、OCR 引擎与大模型密钥、GCP 服务账号密钥 | §4.6、NFR-SEC-009 |

交互与等待反馈规范见 NFR-USAB-004。

### 3.1 报表配置与统计边界

三端复用 `packages/ui` 的受控设计器、网格与六图型 renderer；应用层承担认证、租户、API 编排和语言，纯组件不持有业务权限或数据访问。PC 使用发布网格，LINE 按相同卡片标识与位置排列，admin 的配置预览使用合成数据。

报表服务只持久化草稿、不可变发布配置及模板版本 / 数据源引用。模板报表由受控 SQL 读取正式结果及其自身 mapping，在 PostgreSQL 内安全转换并以 numeric 聚合；诊断与分组共享单条 statement 的读取范围，不拉取原始单据到前端聚合。明细表不要求聚合值，只投影选定字段并分页，页码不持久化。查看/预览/CSV 的授权和提交人范围由服务端重新计算；配置管理不扩大业务数据可见范围。CSV 下载凭证不落库，兑换时重新认证会话与权限。

组织可配置 PostgreSQL 数据源：单条只读 SELECT 经 AST 正向语法校验，以 TLS verify-full 和已校验地址固定连接目标；私网主机须显式允许，拒绝元数据地址与系统数据库地址。连接密码以绑定租户 / 数据源 ID 的 AES-GCM 密文保存，主密钥仅在服务器环境变量中。查询使用只读事务、10 秒 statement timeout，最多 50,000 行 / 8 MiB；类型化结果可在后端有界聚合或明细分页，实际列与保存的字段快照不符时拒绝显示旧结果。外部 SQL 不能证明单据提交人归属，因此实时查询要求组织全量数据浏览权限；admin 报表配置预览仍只用合成数据。

内置 `system-pg` 仅允许平台 admin 直接查询 `reporting` 安全视图；独立 `saiflow_v3_reporter` 账号无系统原始表及写入权限，不能绑定客户报表。个人 / 组织内置基础 Dashboard 由后端以固定 SQL 和服务端授权的租户 / 用户参数读取同一来源，保留原有套餐与单据权限，不受运营报表套餐门槛限制。所有路径均不建立统计缓存或预聚合实体。

### 3.2 正式结果同步边界

正式确认事务只追加同步事件并发送 PostgreSQL NOTIFY，不连接同步库；独立服务通过 LISTEN 与轮询对账当前确认结果，秒级或准实时写入。目标写入前先持久登记尝试规则版本与来源身份，再重新锁定任务与读取当前结果；目标事务先提交，成功状态随后登记，崩溃后仍能幂等重写或清理已删除结果的残留。业务库连接池为 2，同步连接按库与配置版本复用；任务级事务和语句均有超时，源视图仅存在于当前目标事务，参数绑定且不允许 DDL。专用同步账号只有指定同步库的连接、临时表及目标表 DML 权限，不能访问 SaiFlow 业务库；下游只读查询由独立查询服务承担，不改变现有同步写入机制。

删除业务结果触发撤销；手动删除同步记录是顺序屏障，必须先按已同步规则版本删除目标数据，再删除对应记录与同步状态，不改变业务任务或结果。无自动记录清理。同步期间持有该任务行锁，防止首次写入与删除结果竞争导致遗漏撤销。

连接口令由平台 admin 在界面输入，按同步库 ID 绑定 AES-GCM 加密后存业务 PostgreSQL；API、日志及审计不返回口令。解密主密钥 `DATA_SOURCE_KEY` 仅在服务器环境变量 / GitHub Secrets 中，见 [ADR-011](adr/ADR-011-ui-managed-connection-credentials.md)；其他平台凭据继续遵守环境变量边界。

### 3.3 同步库查询边界

按 [ADR-013](adr/ADR-013-integration-query-service.md)，独立查询应用以两个无状态副本运行，经 Caddy 健康路由；下游通过 Header 应用凭据直接 POST 查询已发布规则的当前存量。每次重新检查应用、配对租户授权与发布状态，目标数据仍须验证实际租户归属；共表允许同租户其他规则的行，不放宽租户隔离。

目标查询默认使用同步写入账号的只读会话、一致只读事务与有界连接池；独立只读账号可选，配置后以其数据库权限进一步隔离。查询只生成 SELECT，不能承担写入；复用写入账号时，目标数据只读由会话与事务保证，而非账号本身的权限。系统配置读取、配额与心跳使用独立低权限业务库角色；跨副本配额由 PostgreSQL 分钟计数与有期限租约协调。查询失败不影响确认与同步事件登记，也不承担任何同步写入。两个副本不消除 VPS、Caddy 与 PostgreSQL 单点。

下游普通查询、重试查询、成功确认与失败报告共用应用认证、成对授权和配额。下游处理记录按应用、租户、保留规则编号、单据身份与完整内容版本隔离，系统角色仅在专用处理表登记状态、尝试和仅追加历史；目标库仍只读。首次普通尝试编号 0，失败进入独立重试集合；每应用上限首次下发时快照，重试接受结果仅计次一次，耗尽由平台管理员核对。成功或管理删除只抑制该版本；内容改变重新处理，不恢复旧记录，不修改同步数据。

目标主子记录在同一一致只读事务计算版本，系统状态另取快照，不承诺跨库原子快照或 exactly-once。候选按批扫描且上限 5000，先过滤状态再按有效页取偏移及下一页标记；最终页面在短系统事务重新检查、加锁和完整响应字节校验后下发，竞争整页冲突，不持久化候选和探路记录。

下游监控按实际持久化下发的版本记录计数，与 HTTP 成功数、同步积压独立；当前版本重新解密最小身份并只读探测目标，最多 5000 个主体、两个目标连接和有界超时，不能完整核验时返回未知而非零。平台管理员的状态修改、受控备注及版本屏蔽在同一事务追加变更与审计；不开放自由业务 JSON 编辑、重置或恢复。

仅平台管理员可持续查看应用密钥，绑定应用身份与版本的 AES-GCM 密文存库，主密钥复用服务端 `DATA_SOURCE_KEY`；响应禁止缓存、查看写审计，不扩展数据库、OCR 或大模型口令回显。调用记录只保留白名单元数据，默认 30 天后自动清理；不删除业务数据、同步记录、下游处理记录、处理尝试、屏蔽状态或操作审计。

## 4. 端到端数据流

按 PRD §3.1 的统一五阶段与 §3.2 的 OCR 链路：

```text
① 录入：入口上传 → 后端校验格式与大小 → 原件写入私有 GCS，登记文件元数据与识别任务
        → 校验套餐有效且当月扫描配额未用尽（到期即停）
② 解析：后端调用 OCR 首选引擎 → 失败按两层规则切换到备用引擎（NFR-REL-005）
        → 原始识别载荷写入 PostgreSQL（jsonb，按版本不可变）
        → 大模型模板匹配（无法匹配时由用户选择模板或自由格式）
        → 大模型结构化转换 → 建立单据并保存结构化结果（jsonb），状态为“待核验”；与识别任务状态在同一事务中写入
③ 确认（可选）：用户按模板界面核对、修改并确认；修改记录随单据保存
④ 复核（可选）：按配置进行一级 / 二级复核；状态为“待复核”，复核记录随单据保存
⑤ 正式业务数据：状态改为“正式业务数据”；可导出 Excel（导出文件存 GCS）；报表方式 A 直接查询
```

- 结构化文件导入（P1）跳过 ② 中的 OCR 与大模型，按字段名直接解析；界面直接录入（P2）跳过 ②。
- 识别任务的状态、页数与所用引擎记录在 PostgreSQL，作为月扫描配额计量（每页一次）与调用观测（NFR-PERF-009）的依据。
- 浏览器只通过经认证的 API 访问内容，不持有 GCS、数据库、OCR 或大模型凭据；原件、页面预览与导出文件都由后端读出后返回（B-3 起）。LINE 内置浏览器把下载交给系统浏览器时没有会话，后端签发 60 秒的下载凭证代替（FR-ENTRY-015），凭证在会话注销后失效。
- ② 由识别服务异步执行；入口轮询识别任务的阶段，结果页在模板匹配完成前显示“匹配中”。

## 5. 部署模型

| 方面 | 选择 |
|------|------|
| 服务器 | 生产与开发/测试两个独立环境，各自的服务器经本环境独享的 VLAN 互连；公网只开放 80/443 与 SSH（11022）。服务器清单见 ADR-008 |
| 后端 | 后端 API 容器，以及同一镜像的三个后台进程：提醒服务 `saiflow-be-reminders`、识别服务 `saiflow-be-ocr` 与结果同步服务 `saiflow-be-sync` |
| 前端 | 三个前端容器，各用一个子域名：`saiflow-app.aibaba.asia`（web-pc 企业版）、`saiflow-admin.aibaba.asia`（admin 后台）、`saiflow-line2.aibaba.asia`（LINE 小程序）；每个子域名下的 `/api` 由 Caddy 转给后端，前后端同源 |
| 服务命名 | `saiflow-<be 或 fe>-<目录名>`：`saiflow-be-api`（后台进程为 `saiflow-be-reminders`、`saiflow-be-ocr`、`saiflow-be-sync`）、`saiflow-fe-web-pc`、`saiflow-fe-web-admin`、`saiflow-fe-line-mini`；镜像与 Compose 服务同名 |
| 入口 | Caddy 容器，自动申请 HTTPS 证书 |
| 数据 | PostgreSQL 容器（数据在 Docker 数据卷）：只接受本机 Docker 内部网络与本环境专用内网的连接，不对公网开放；数据库管理工具 Archery 经内网连接（ADR-012）。私有 GCS Bucket |
| 备份 | 每天导出数据库，本地保留 7 天，并立即复制到 GCS 备份桶（保留 30 天） |
| 密钥 | 服务器环境变量文件在运行时注入，不写入源码或镜像 |
| 发布 | GitHub Actions 手动触发：构建镜像推到 GHCR → SSH 登录 VPS → 数据库迁移 → `docker compose` 更新 → 健康检查（ADR-006 §6、ADR-008）；发布记录写入对应 change 的 `verification.md`，不写入本文件 |
| 数据驻留 | 服务器与数据库在泰国；GCS 桶在境外，须满足 OQ-7 评估 |

## 6. 安全性与可靠性

- **身份模型：** 内部以唯一用户 ID 标识用户；LINE 身份 ID、邮箱、手机号及将来的 OAuth 为指向它的关联身份。LINE OA、LIFF 小程序与 web-pc 的 LINE 登录属于同一个 LINE Provider（NFR-COMPAT-008）。
- **认证方式：** LINE 小程序与 web-pc 企业版使用 LINE 登录，游客可免登录试用；web-pc admin 后台使用与客户账号隔离的独立账号（NFR-SEC-011）。
- **租户隔离与授权：** 每次访问都在服务端按当前租户与权限点校验；没有“数据浏览”权限的成员只能访问本人提交的单据；平台 admin 能力不能分配给租户角色（PRD §4.9）。
- **密钥与外部服务：** 平台数据库、OCR、大模型与 GCP 服务账号凭据只在服务器环境变量文件与服务端；界面管理的连接口令按 ADR-011 以绑定连接 ID 的密文存储，主密钥仅在服务器环境变量中；单据内容只由服务端发送给外部服务（NFR-SEC-009、NFR-SEC-012）。
- **存储：** 私有 Bucket，GCS 静态加密；原始载荷按版本不可变；VPS 上数据库与备份的加密方式待 OQ-30（NFR-SEC-001/002/010）。
- **审计：** 改变状态的操作（含 admin 写操作）写入仅追加的操作日志（NFR-SEC-004/005）。
- **可靠性：** 单份单据失败相互隔离且可重试；OCR 两层切换（NFR-REL-005）；单据结果与识别任务在同一事务中写入，重试按幂等键不产生重复结果（NFR-REL-003/004）。
- **单点：** 一台服务器承载全部服务与数据库，宕机即全部不可用；磁盘损坏时依赖 GCS 上的备份恢复。投产前重新评估。

## 7. 架构决策

| ADR | 决策 | 状态 |
|-----|------|------|
| ADR-001 | Google Cloud：Cloud Run + Cloud SQL PostgreSQL + 私有 GCS | superseded（ADR-008） |
| ADR-005 | 关系数据库迁移至自建 PostgreSQL | reverted；自建 PostgreSQL 由 ADR-008 定为正式方案 |
| ADR-006 | AI Native 开发模式；代码按模块重建，旧代码移入 `legacy/` | accepted |
| ADR-007 | v3 存储边界：表单数据存 Firestore，系统数据存 Cloud SQL；取消 Cloud Functions 关系投影 | superseded（ADR-008） |
| ADR-008 | 运行环境改为 VPS + Docker；表单数据存 PostgreSQL jsonb；对象保持私有 GCS | accepted |
| ADR-011 | 界面输入连接口令，按连接 ID 加密存 PostgreSQL；主密钥仅服务端环境变量 | accepted |

v2 中列为 proposed 的 ADR-002（可插拔 OCR 引擎）已由 PRD §4.6 的首选/备用引擎配置覆盖；ADR-004（Cloud Functions 模板转换）已由 ADR-007 取代；ADR-003（ERP 适配器）随 V2.0 再议。

## 链接

- ADR：[`ADR-001-cloud-native-deployment.md`](./ADR-001-cloud-native-deployment.md)、[`ADR-005-self-hosted-postgresql.md`](./ADR-005-self-hosted-postgresql.md)、[`adr/ADR-006-ai-native-workflow.md`](./adr/ADR-006-ai-native-workflow.md)、[`adr/ADR-007-v3-storage-boundary.md`](./adr/ADR-007-v3-storage-boundary.md)、[`adr/ADR-008-vps-docker-hosting.md`](./adr/ADR-008-vps-docker-hosting.md)
- 数据模型：[`Data-Model.md`](./Data-Model.md)
- PRD：[`../10-product/PRD-SaiFlow.md`](../10-product/PRD-SaiFlow.md)
- NFR：[`../20-requirements/non-functional/NFR.md`](../20-requirements/non-functional/NFR.md)

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 3.19.0 | 2026-12-24 | Product Engineering | 增加服务端 subscription Checkout、发票核验与客户门户的自动续费边界（ADR-015） |
| 3.18.0 | 2026-12-17 | Product Engineering | Caddy 增加自研 Monitor 监控服务的内网入口（`monitor-entry`，ADR-008） |
| 3.17.0 | 2026-12-10 | Product Engineering | 增加版本级下游处理、系统状态限定写入、有效分页与独立实时监控边界（FR-ENTRY-030..041，ADR-013） |
| 3.16.0 | 2026-12-06 | Product Engineering | ADR-013 §4 修订：同步库查询默认复用写入账号的只读会话，独立只读账号可选 |
| 3.15.0 | 2026-12-05 | Product Engineering | ADR-013：独立双副本只读查询、配对租户授权、PostgreSQL 配额与应用密钥查看边界 |
| 3.14.0 | 2026-12-04 | Product Engineering | §镜像与部署：develop 自动部署 test、生产从 release 手动部署（`branch-deploy-flow`） |
| 3.13.0 | 2026-12-04 | Product Engineering | `db-intranet-access`：数据库只接受本机 Docker 内部网络与本环境专用内网的连接；部署模型的服务器描述改为两个环境（ADR-012） |
| 3.12.0 | 2026-12-03 | Product Engineering | 独立正式结果同步进程、多同步库与事务对账 / 删除屏障；连接口令按 ADR-011 加密存储 |
| 3.11.0 | 2026-11-22 | Product Engineering | PostgreSQL 数据源 TLS / 只读 / 有界查询边界、明细分页与固定系统来源 Dashboard |
| 3.10.0 | 2026-11-15 | Product Engineering | `docai-backup-engine`：OCR 引擎改为 TextIn、Google Document AI OCR（asia-southeast1） |
| 3.9.0 | 2026-11-11 | Product Engineering | 补充三端报表与模板管理职责、共享组件边界、配置持久化/实时 numeric 查询和 admin 合成预览隔离 |
| 3.8.0 | 2026-11-07 | Product Engineering | 前端表按 ADR-010：小程序改用 Tailwind CSS + shadcn/ui，三个前端的界面按 STD-008（变更 `ui-restyle`） |
| 3.7.0 | 2026-11-06 | Product Engineering | B-3（`ocr-scan-flow`）：识别服务 `saiflow-be-ocr` 承担 OCR 调用、引擎切换与大模型匹配转换；原件存私有 GCS 桶，文件由后端代为读取，LINE 内下载用 60 秒下载凭证（取代签名 URL 的设想） |
| 3.6.0 | 2026-11-06 | Product Engineering | B-5c：web-pc 企业版的职责与前端要点（LINE 网页登录、注册引导、三种语言） |
| 3.5.0 | 2026-11-06 | Product Engineering | B-5b：admin 后台的职责与前端要点（中文/英文、history 路由、会话失效回原页面）；OCR 与大模型密钥只在服务器环境变量文件中，后台只显示是否已配置 |
| 3.4.0 | 2026-11-05 | Product Engineering | B-5a：LINE 小程序的前端要点（hash 路由、Cookie 会话、LIFF 的用途、本机保存的偏好） |
| 3.3.0 | 2026-11-04 | Product Engineering | 按 PRD v3.4：团队租户改称组织，取消原地升级，组织由申请与审批建立 |
| 3.2.2 | 2026-11-03 | Product Engineering | §5 LINE 小程序子域名改为 `saiflow-line2.aibaba.asia`（负责人 2026-11-03） |
| 3.2.1 | 2026-11-03 | Product Engineering | B-1：§0 web-pc 拆为企业版与 admin 后台两个应用；§5 三个子域名与服务命名规则；部署说明见 `docs/deployment/README.md` |
| 3.2.0 | 2026-11-02 | Product Engineering | 按 ADR-008：运行平台改为 LightNode VPS + Docker Compose，入口 Caddy；Firestore 与 Cloud SQL 合并为一个 PostgreSQL（识别结果用 jsonb）；GCS 保持并用签名 URL 下载；Secret Manager 改为服务器环境变量文件；部署改为 GHCR + SSH；新增备份与单点说明；ADR-001、ADR-007 标记取代 |
| 3.1.0 | 2026-10-30 | Product Engineering | 按 PRD v3.2：月扫描配额计量；用量提醒与通知渠道；admin 后台职责含团队租户开通与成员人数上限 |
| 3.0.0 | 2026-10-30 | Product Engineering | 按 PRD v3.1 与 ADR-007 重写为 v3 目标架构（三个入口、OCR 首选/备用引擎、大模型、表单数据存 Firestore、系统数据存 Cloud SQL）；删除实现细节与发布记录；旧实现细节见 tag legacy-v1 |
| 2.5.1 | 2026-10-28 | Product Engineering | FR-SYS-001/011：记录 LIFF 有界 Promise、20 秒超时、安全分类、一次官方入口恢复与 sessionStorage 限制、Back/卸载请求失效；16 项隔离源码检查、25 项冻结构建浏览器、6 项模块及类型检查/生产构建通过；修复旧前端 workspaces/new API tenants 发布不匹配，新22版100%切流、真实域名7静态哈希一致，真实手机验收状态见 §5 |
| 2.5.0 | 2026-10-28 | Product Engineering | FR-SYS-012/013/015/017/018：§6 权益章节改写为租户订阅模型（归属只有 `tenant_id`，`subscriptions` 持久化默认一个月 Kinder、个人按 `tenants.created_at`、企业按 `enterprises.verified_at`，审批写有效期、同档续费允许、降档 409），到期硬停 402 `plan.expired` 且历史可读，唯一计量 OCR_PAGE 按泰国自然月统计 `ocr_jobs.page_count`；删除 FREE 档、赠送额度、`quota_ledger` 与 `free_tasks`/`paid_pages`/`OCR_TASK` 计量表述；新增到期提醒五节点（`uq_plan_reminder_stage` 幂等、不回补、游客不提醒、worker 低频扫描、`PLAN_REMINDERS_ENABLED`）与通知中心；FR-SYS-015 手机号改为个人中心可改可清空。本次为文档与已实现代码对齐，未新增线上发布证据 |
| 2.4.5 | 2026-10-27 | Product Engineering | FR-SYS-001/010..014/017、FR-VERIFY-016/017：记录 334 项隔离后端、21 项最终构建浏览器、6 项 OAuth 模块模拟与 9 项会话边界通过；退出失败锁壳及 Back/刷新撤销后回游客首页；新 API/前端 revision、镜像摘要与 100% 切流、静态哈希/健康/认证/原 Cloud SQL 与 SMTP 引用核验、标签移除及单次 ERROR 日志零条；无真实账户测试/schema 迁移，保留真实 LINE/收件箱/数据库并发/防猜码未验证边界 |
| 2.4.4 | 2026-10-27 | Product Engineering | FR-SYS-001/010..014/017：同步 Cookie/游客启动、显式 LINE 兑换、退出失败刷新撤销与 401 恢复；仅结果 Continue 的 auth/注册、pending 分离、取消保留权限与不自动确认；动态 DEFAULT Kinder、APPROVED 优先、独立赠送/月页计量、企业隔离及服务端注册门禁；保留 SMTP/行锁/环境安全边界；本轮仅契约待验证、不改代码或部署，既有 revision/发布记录仅作历史且不覆盖本轮 |
| 2.4.3 | 2026-10-27 | Product Engineering | FR-SYS-014：记录登录刷新注册状态并发保护、221 项隔离测试、SMTP 本地与最终镜像 Cloud Run 自测确认接收、Secret Manager 版本引用及 API/前端 100% 切流核验；临时标签/任务已清理，明确收件箱/真实 LINE/数据库并发与验证码防猜码机制未覆盖，不改变游客/个人中心业务 |
| 2.4.2 | 2026-10-27 | Product Engineering | FR-SYS-014：注册手机号可编辑且可选、邮箱默认取验证后的 LINE token；§6 纳入标准库 TLS SMTP 验证码及 MAIL_* 环境配置，发件人改用 Gmail，PASSWORD 仅 Secret Manager 注入；映射 AC-FR-SYS-014-04/05，明确本次验证与发布未完成；保留 §5 与既有版本发布事实，不扩展游客/个人中心/换邮箱业务规则 |
| 2.4.1 | 2026-10-27 | Product Engineering | §6 新增 FR-SYS-001 认证环境边界：生产真实 LINE、本地显式启用 dev、Cloud Run 禁用 dev、请求与旧会话拒绝及不回退；映射 AC-FR-SYS-001-04/05/06，配置 LINE/LIFF ID、升级 LIFF SDK 2.31.1 并记录线上发布核验；保留 FR-SYS-014/016 注册与发信范围及 2.4.0 Cloud SQL 回切内容 |
| 2.4.0 | 2026-10-27 | Product Engineering | 恢复 Cloud SQL PostgreSQL 18.6（saiflow-dev/postgres.saiflow）、Cloud Run Unix 套接字与本地 TLS TCP；记录 saiflow_api、Secret Manager 版本 1，并恢复 ADR-001 accepted、标记 ADR-005 reverted |
| 2.3.0 | 2026-10-26 | Product Engineering | 按 ADR-005 将关系数据库由 Cloud SQL PostgreSQL 18.6 切换为自建 PostgreSQL 17.6（odoo.saiflow）；更新技术基线与数据库连接方式 |
| 2.2.1 | 2026-10-18 | Product Engineering | 新增 §3.1 LINE Mini App 品牌等待设计：共享 BrandLoading.vue 四种 variant 与 label、品牌动效及 reduced-motion；映射 NFR-USAB-004 与已有 AC，不改变业务流程 |
| 2.2.0 | 2026-10-12 | Product Engineering | 新增“0. 技术基线”章节，汇总前后端、数据库、云服务、外部服务与工程工具链；明确版本号以配置文件为唯一事实来源 |
| 2.1.0 | 2026-10-07 | Product Engineering | 新增 TextIn、Firestore、Cloud Functions 模板转换与可选 Dataflow 架构 |
| 2.0.1 | 2026-10-02 | Product Engineering | 将人类可读内容翻译为简体中文 |
| 2.0.0 | 2026-10-01 | Product Engineering | 按 ADR-001 采用 Google Cloud Cloud Run、Cloud SQL PostgreSQL 18.6 和私有 GCS 架构 |
| 1.0.0 | 2026-09-10 | Product Engineering | 根据 PRD 生成初始 local-first 架构 |
