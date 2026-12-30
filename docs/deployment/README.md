---
doc_id: OPS-001
title: "SaiFlow — 部署与运维说明（生产与测试环境）"
type: guide
status: active
version: 1.25.0
updated: 2026-12-30
owner: Product Engineering
related: [ADR-008, ADR-012, ADR-013, FR-PLAT-005, FR-PLAT-006, FR-ENTRY-025]
doc_source: manual
---

# SaiFlow — 部署与运维说明（生产与测试环境）

> 运行环境见 [`ADR-008`](../30-design/adr/ADR-008-vps-docker-hosting.md)：生产与测试各用一台 LightNode VPS（Ubuntu 24.04），各自用 Docker Compose 运行 PostgreSQL、后端、三个前端与 Caddy。脚本在 `scripts/`，Compose 与 Caddy 配置在 `scripts/deploy/`。部署记录写在对应 change 的 `verification.md`，不写在这里。

## 1. 地址

| 应用 | 地址 | Compose 服务 |
|------|------|--------------|
| web-pc 企业版 | https://saiflow-app.aibaba.asia | `saiflow-fe-web-pc` |
| admin 后台 | https://saiflow-admin.aibaba.asia | `saiflow-fe-web-admin` |
| LINE 小程序 | https://saiflow-line2.aibaba.asia | `saiflow-fe-line-mini` |
| 后端 | 以上每个地址下的 `/api`（健康检查 `/api/v1/health`） | `saiflow-be-api` |

| 环境 | 服务器（SSH 11022） | APP_HOST | ADMIN_HOST | LINE_HOST |
|------|--------------------|----------|------------|-----------|
| production | `130.94.24.117` | `saiflow-app.aibaba.asia` | `saiflow-admin.aibaba.asia` | `saiflow-line2.aibaba.asia` |
| test | `38.60.156.234` | `dev-saiflow-app.aibaba.asia` | `dev-saiflow-admin.aibaba.asia` | `dev-saiflow-line.aibaba.asia` |

公网只开放 80、443（Caddy）与 SSH 11022；数据库端口不对公网开放，只在本环境专用内网上可以访问（§2.11，ADR-012）。测试域名需要负责人配置 DNS 后才能取得公网 HTTPS 证书。

迁移过渡期 DNS 仍指向旧服务器时，旧机 Caddy 将原生产域名经 HTTPS/SNI 转发到新机，旧机测试域名仍访问本地测试服务；生产只有新机数据库可写。负责人将三个生产 A 记录切到新机并确认生效后，才能移除转发规则。过渡期间不要部署 test：工作流会复制标准 Caddyfile，替换转发配置。

## 2. 一次性配置（按顺序，只做一次）

### 2.1 DNS

在 `aibaba.asia` 的 DNS 中，三个生产 A 记录 `saiflow-app`、`saiflow-admin`、`saiflow-line2` 指向 `130.94.24.117`；三个测试 A 记录 `dev-saiflow-app`、`dev-saiflow-admin`、`dev-saiflow-line` 指向 `38.60.156.234`。DNS 由负责人操作，不由迁移脚本修改。新生产预切换验证复用迁移的现有证书；新测试域名需 DNS 生效后 Caddy 才能申请证书。

### 2.2 部署密钥（在你自己的电脑上）

```bash
ssh-keygen -t ed25519 -f saiflow_deploy_key -N "" -C "saiflow-deploy"
```

得到 `saiflow_deploy_key`（私钥，只放进 GitHub Secrets，之后从电脑删除）与 `saiflow_deploy_key.pub`（公钥，给服务器）。

### 2.3 GCP 备份桶（Cloud Shell，有项目管理权限的人）

```bash
GCP_PROJECT_ID=saiflow-509205 BACKUP_BUCKET=saiflow-db-backup bash scripts/gcp-backup-bootstrap.sh
```

建私有桶（30 天后自动删除）与服务账号 `saiflow-v3-backup`（只能在这个桶里新增和读取文件，不能删除或覆盖），并在当前目录生成密钥文件。若组织策略禁止创建服务账号密钥，脚本会在最后一步报错，需要先在 GCP 中放开该策略。

### 2.4 VPS 初始化（以 root 执行）

```bash
scp -P 11022 scripts/vps-bootstrap.sh saiflow_deploy_key.pub root@<VPS_IP>:/root/
ssh -p 11022 root@<VPS_IP> 'bash /root/vps-bootstrap.sh /root/saiflow_deploy_key.pub gs://saiflow-db-backup'
```

安装 Docker 与 Compose；建账号 `deploy`（只能用密钥登录，属于 `docker` 组）；建 `/opt/saiflow` 与只有 `deploy` 可读的 `.env`（数据库口令随机生成）；安装每天 03:00（曼谷时间）运行的备份定时器。不改防火墙与 SSH 配置。

然后把 2.3 生成的密钥放到服务器（并从 Cloud Shell 删除）：

```bash
scp -P 11022 saiflow-v3-backup-key.json root@<VPS_IP>:/opt/saiflow/secrets/gcs-backup.json
ssh -p 11022 root@<VPS_IP> 'chown deploy:deploy /opt/saiflow/secrets/gcs-backup.json && chmod 600 /opt/saiflow/secrets/gcs-backup.json'
```

### 2.5 GitHub Environment 设置（Settings → Environments）

创建 `production` 与 `test`，分别配置下表，不共用 SSH 部署私钥：

| 类型 | 名称 | 值 |
|------|------|----|
| Secret | `VPS_SSH_KEY` | 所选环境部署账号的私钥全文 |
| Secret | `VPS_KNOWN_HOSTS` | 所选服务器端口 11022 的固定主机密钥 |
| Variable | `VPS_HOST` | §1 中所选服务器 IP |
| Variable | `APP_HOST` / `ADMIN_HOST` / `LINE_HOST` | §1 中所选环境的三个域名 |
| Variable（production） | `LIFF_ID` / `LINE_CHANNEL_ID` | 生产公开频道 ID，见 §2.6 |
| Variable（test） | `TEST_LIFF_ID` / `TEST_LINE_CHANNEL_ID` | 独立测试频道 ID；未配置则测试构建为空，不回退到生产频道 |

GitHub 不接受空变量，因此测试使用独立变量名。生产/测试镜像标签为 `<提交 SHA>-production` / `<提交 SHA>-test`，后端健康版本仍为原提交 SHA，避免不同频道的前端互相覆盖。

双环境 workflow 未提交发布前，现有 Deploy 仍读取仓库级变量与 Secrets；这些兼容配置只表示 production，目标为新生产服务器，不能用于发布测试。环境设置准备好不等于双环境 workflow 已上线。

镜像推送与服务器拉取都用工作流自带的临时令牌，不需要另建镜像仓库密码；服务器在每次部署结束时退出登录（FR-PLAT-005）。

### 2.6 LINE 登录与发信（B-2a 起；不填则对应功能返回 503）

1. **LINE Developers**（与 LINE OA、LIFF 同一个 Provider，NFR-COMPAT-008）：
   - LIFF 端点：`https://saiflow-line2.aibaba.asia/`；记下 LIFF ID，在 GitHub 仓库 Settings → Secrets and variables → Actions → **Variables** 中新建 `LIFF_ID`（公开值，不是密钥），部署时写入小程序；
   - LINE OA 底部菜单的 `register` 按钮链接：`https://liff.line.me/<LIFF_ID>?entry=register`；成员邀请链接的格式为 `https://liff.line.me/<LIFF_ID>?invite=<凭据>`，由小程序生成；
   - 小程序所在的是 **LINE MINI App 频道**（现为 `2012285576`）：记下它的 Channel ID 与 Channel secret；这种频道没有回调地址设置；
   - web-pc 的 LINE 登录（B-5c 起）：在 **同一个 Provider** 下另建一个 **LINE Login 频道**（现为 `saiflow-web`，`2012428743`；同一个 Provider 下用户的 LINE 身份 ID 相同，所以是同一个账号），App types 勾选 Web app，不要求两步验证；在它的 **LINE Login** 标签的 Callback URL 中登记 `https://saiflow-app.aibaba.asia/login`；记下它的 Channel ID 与 Channel secret；
   - web-pc 打包时需要两个公开值，都放在 GitHub 仓库 **Variables**：上面的 `LIFF_ID`（web-pc 生成小程序的注册链接与邀请链接），以及 `LINE_CHANNEL_ID`——**填 web-pc 的 LINE Login 频道 ID**（`2012428743`），web-pc 用它跳转到 LINE 授权页。改变量后要重新运行 `Deploy`。
2. 以 `deploy` 编辑 `/opt/saiflow/.env`（权限保持 600），填写：

   | 变量 | 值 |
   |------|----|
   | `LINE_CHANNEL_ID` / `LINE_CHANNEL_SECRET` | 小程序的 LINE MINI App 频道 |
   | `LINE_WEB_CHANNEL_ID` / `LINE_WEB_CHANNEL_SECRET` | web-pc 的 LINE Login 频道；不填时 web-pc 登录沿用上一行的频道 |
   | `LINE_LOGIN_REDIRECT_URIS` | 上面登记的回调地址，多个用逗号分隔；web-pc 为 `https://saiflow-app.aibaba.asia/login`，与 LINE 后台登记的必须完全一致 |
   | `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY` | 如 Gmail：`smtp.gmail.com` / `587` / `starttls`（`465` 端口对应 `ssl`） |
   | `SMTP_USERNAME` / `SMTP_PASSWORD` | 发信账号与应用专用密码 |
   | `SMTP_FROM` | 发件人，如 `SaiFlow <账号地址>` |

   较早初始化的服务器没有这些行，手工追加即可。改完后重新运行一次 `Deploy`（或 `docker compose up -d`）使后端读到新值。
3. 验证发信：`docker compose exec -T saiflow-be-api python -m app.cli smtp-check <你的邮箱>` → `smtp OK`，并确认收到邮件。失败时会显示原因：`535` 表示账号或密码被拒（Gmail 须用 16 位应用专用密码；个人 Outlook.com / Hotmail 账号已不支持口令发信，不能使用），连接断开或超时则检查端口与 `SMTP_SECURITY` 是否对应。改 `.env` 后须 `docker compose up -d --force-recreate saiflow-be-api` 才会生效。

### 2.7 平台 admin 后台账号

只能在服务器上用命令管理（FR-SYS-019），口令从标准输入读取，不会出现在命令历史里：

```bash
cd /opt/saiflow
docker compose exec -T saiflow-be-api python -m app.cli admin-create <用户名>        # 然后输入口令（至少 12 个字符）回车
docker compose exec -T saiflow-be-api python -m app.cli admin-reset-password <用户名> # 重设口令并解除锁定
docker compose exec -T saiflow-be-api python -m app.cli admin-disable <用户名>        # 停用并结束其会话
```

连续 5 次输错口令锁定 5 分钟；后台 30 分钟无操作需重新登录。

admin 也可以登录后台，在右上角“修改密码”中修改本人口令（B-5b 起，FR-SYS-061）：须输入当前口令，新口令至少 12 个字符；修改后该账号在其他设备上的会话全部退出，当前会话保持登录；当前口令连续输错同样计入锁定。忘记口令时仍用上面的 `admin-reset-password`。

### 2.8 OCR 引擎与大模型的密钥（B-5b 起）

密钥只放在 `/opt/saiflow/.env`，不入库，后台只显示“已配置 / 未配置”（FR-SYS-005、072）。引擎、重试次数、切换阈值、试探间隔、大模型地址与模型名称在后台“OCR 与 LLM”页修改。

| `.env` 变量 | 用途 |
|------|------|
| `TEXTIN_APP_ID`、`TEXTIN_SECRET_CODE` | TextIn（两项都填才算已配置） |
| `DOCAI_PROJECT_ID`、`DOCAI_LOCATION`、`DOCAI_PROCESSOR_ID`、`DOCAI_PROCESSOR_VERSION` | Google Document AI OCR（备用引擎，取代原 Google Cloud Vision）：GCP 项目 ID、处理器地区（默认 `asia-southeast1`）、处理器 ID、处理器版本（留空用处理器的默认版本）。不另设密钥，使用 §2.10 的 `GCS_CREDENTIALS_FILE` 服务账号登录；项目、处理器与该文件都在才算已配置 |
| `LLM_API_KEY` | 大模型（地址与模型名称在后台配置） |

**Document AI 处理器（一次性，GCP 控制台）：** Document AI → 处理器库 → “Enterprise Document OCR” → 创建处理器，地区选 `asia-southeast1`（新加坡，与曼谷相邻；处理器不能改地区）；创建后在“管理版本”中把默认版本设为 `pretrained-ocr-v2.1.1-2025-01-31`，把处理器 ID 填入 `DOCAI_PROCESSOR_ID`，并在 `.env` 写 `DOCAI_PROCESSOR_VERSION=pretrained-ocr-v2.1.1-2025-01-31`（处理器新建时的默认版本 `pretrained-ocr-v1.0-2020-09-23` 读不出泰文，2026-11-15 实测）。在 IAM 中给 `GCS_CREDENTIALS_FILE` 的服务账号加上角色“Document AI API User”（`roles/documentai.apiUser`）。原 `GOOGLE_VISION_API_KEY` 不再使用，可从 `.env` 删除。

改 `.env` 后执行 `docker compose up -d --force-recreate saiflow-be-api saiflow-be-ocr` 才会生效：后台显示配置状态，识别服务 `saiflow-be-ocr`（§2.10）用它们调用引擎与大模型。

### 2.9 提醒（B-2d 起）

服务 `saiflow-be-reminders` 每 15 分钟检查一次到期提醒、用量提醒与组织免费额度的到期提醒（FR-SYS-018、035、038、037），发站内通知，并用 §2.6 的发信配置发邮件。它随部署自动启动，不对外开放端口。

```bash
cd /opt/saiflow
docker compose logs --tail 50 saiflow-be-reminders                                  # 每次检查一行：reminders OK (<n> created)
docker compose exec -T saiflow-be-reminders python -m app.cli reminders-run-once    # 立即检查一次
```

- **停用发送：** 在 `.env` 中设 `REMINDERS_ENABLED=false`，然后 `docker compose up -d saiflow-be-reminders`。恢复时改回 `true` 并执行同一命令。停用期间错过的提醒不会补发。
- 同一提醒最多发送一次；邮件发送失败不重试，站内通知照常保留。

### 2.10 原件存储桶与识别服务（B-3 起）

上传的原件、PDF 页面预览与导出的 Excel 存在一个私有 GCS 桶里，由后端代为读取，不对外公开（ADR-008）。不配置桶时上传接口返回 503。

**1. 建桶与服务账号**（Cloud Shell，有项目管理权限的人；`<env>` 为 `dev` 或 `prod`）：

```bash
PROJECT=saiflow-509205 ENV=dev
gcloud storage buckets create gs://saiflow-docs-$ENV --project=$PROJECT --location=asia-southeast1   --uniform-bucket-level-access --public-access-prevention
gcloud iam service-accounts create saiflow-v3-docs-$ENV --project=$PROJECT
gcloud storage buckets add-iam-policy-binding gs://saiflow-docs-$ENV   --member=serviceAccount:saiflow-v3-docs-$ENV@$PROJECT.iam.gserviceaccount.com --role=roles/storage.objectAdmin
gcloud iam service-accounts keys create gcs-sa.json   --iam-account=saiflow-v3-docs-$ENV@$PROJECT.iam.gserviceaccount.com
```

服务账号只在这个桶上有对象管理权限，不能访问其他桶。

**2. 放密钥**：先把 `gcs-sa.json` 从 Cloud Shell 下载到本机（Cloud Shell 菜单 → Download），再传到 VPS 的 `/opt/saiflow/secrets/`：

```bash
# 本机
scp -P 11022 gcs-sa.json deploy@<VPS>:/tmp/gcs-sa.json && rm gcs-sa.json
# VPS，以 root（第一次部署之后，deploy 已不能写这个文件夹）
mkdir -p /opt/saiflow/secrets && mv /tmp/gcs-sa.json /opt/saiflow/secrets/
# 立即整理所有者与权限（不必等下次部署），以 deploy 执行
su - deploy -c 'bash /opt/saiflow/secrets-perms.sh'
```

**所有者与权限由部署自动整理：** 后端与识别服务在容器里以镜像中的用户 `app`（uid 从镜像读取，现为 `10001`）运行，文件夹与它们的密钥必须属于这个用户，否则容器读不到（`Permission denied`）。每次 `Deploy` 拉取镜像后都会运行 `secrets-perms.sh`：用后端镜像起一个临时的 root 容器，把文件夹设为 `app` 所有、700；把 `GCS_CREDENTIALS_FILE` 指的文件设为 `app` 所有、600；其他文件（备份密钥 `gcs-backup.json`）仍归 `deploy`、600，后端读不到它（备份在自己的容器里以 root 读取，不受影响）。换服务器或换密钥后无需手工 `chown`。

Compose 把服务器上的 `/opt/saiflow/secrets/` 只读挂到两个容器里的 `/run/secrets/`，所以 `.env` 里写的是容器内的路径 `/run/secrets/gcs-sa.json`。检查：`docker compose exec -T saiflow-be-api ls -l /run/secrets/` 应列出 `gcs-sa.json`。

**3. `.env`：**

| 变量 | 值 |
|------|------|
| `GCS_BUCKET` | `saiflow-docs-<env>` |
| `GCS_CREDENTIALS_FILE` | `/run/secrets/gcs-sa.json` |
| `DOWNLOAD_TICKET_SECRET` | `openssl rand -hex 32` 的结果；在 LINE 内下载 Excel 用的 60 秒下载凭证靠它签名，不填则 LINE 内导出返回 503 |
| `OCR_WORKER_ENABLED` | `true`（默认） |

再确认 §2.8 的四个引擎与大模型密钥已填。改完执行 `docker compose up -d --force-recreate saiflow-be-api saiflow-be-ocr`。

**4. 识别服务 `saiflow-be-ocr`：** 随部署自动启动，不对外开放端口；依次识别排队的任务、做模板匹配与转换，并清理过期的上传。

```bash
cd /opt/saiflow
docker compose logs --tail 50 saiflow-be-ocr                                       # 每个任务的识别与转换结果
docker compose exec -T saiflow-be-ocr python -m app.cli ocr-worker-run-once        # 立即处理一轮
```

- **暂停识别：** `.env` 设 `OCR_WORKER_ENABLED=false`，然后 `docker compose up -d saiflow-be-ocr`。暂停期间新任务停在“识别中”，恢复后继续处理；预占的扫描次数不会丢失。
- 服务重启时，正在识别或转换的任务会自动恢复或标为失败并退还扫描次数，不需要手工处理。

### 2.11 内网访问与 Archery（ADR-012）

开发/测试环境有两台服务器，经独享的 VLAN 互连：`dev-saiflow-01`（公网 `38.60.156.234`，内网 `172.16.1.151`）运行 SaiFlow；`dev-saiflow-02`（公网 `38.60.254.45`，内网 `172.16.1.185`）运行 Archery。生产环境只有一台服务器（公网 `130.94.24.117`，内网 `10.73.151.250`），SaiFlow 与 Archery 同机；Caddy 在容器内，经本机内网地址访问 Archery，不能用 `127.0.0.1`。Archery 的端口只能发布在内网地址上（如 `10.73.151.250:9123:9123`），不能发布在 `0.0.0.0`，否则 Docker 会绕过防火墙把它暴露到公网。

1. 以 `deploy` 在运行 SaiFlow 的服务器上编辑 `/opt/saiflow/.env`（保持权限 600），开发/测试环境的值如下：

   ```bash
   DB_BIND_IP=172.16.1.151                   # 本机内网 IPv4；数据库只发布在这个地址上
   ARCHERY_HOST=dev-archery.aibaba.asia      # DNS 须指向本机公网 IP；与下一行同时设置或同时留空
   ARCHERY_UPSTREAM=172.16.1.185:9123        # Archery 的内网 IPv4:端口
   ```

   生产环境的值：

   ```bash
   DB_BIND_IP=10.73.151.250
   ARCHERY_HOST=archery.aibaba.asia          # DNS 指向 130.94.24.117
   ARCHERY_UPSTREAM=10.73.151.250:9123       # Archery 与 SaiFlow 同机，用本机内网地址
   ```

   部署会校验：`DB_BIND_IP` 和 `ARCHERY_UPSTREAM` 必须是内网（私有）IPv4，否则在改动任何服务之前停止。
2. 运行一次 `Deploy`。部署会把要加载的 Compose 文件写入 `.env` 的 `COMPOSE_FILE`，所以本文其他章节中在 `/opt/saiflow` 执行的 `docker compose` 命令会加载同样的配置。不要手动修改这一行；不要用 `-f compose.yaml` 单独启动服务，否则数据库端口和 Archery 入口会被收回。
3. 在 Archery 中添加 PostgreSQL 实例：主机为运行 SaiFlow 的服务器的内网 IP（开发/测试为 `172.16.1.151`，生产为 `10.73.151.250`，不能用 `localhost`），端口 `5432`，账号和口令为 `.env` 中的 `POSTGRES_USER`、`POSTGRES_PASSWORD`。权限与审计在 Archery 内部配置。轮换管理员口令时，要同时更新 `.env` 和 Archery。
4. Archery 放在 Caddy 后面，需要在 Archery 自己的配置里把 `https://dev-archery.aibaba.asia`（生产为 `https://archery.aibaba.asia`）设为可信来源，否则登录时可能报 CSRF 错误（Archery 的配置不在本仓库内）。
5. 验证：在 `dev-saiflow-02` 上执行 `nc -z -w 5 172.16.1.151 5432` 应成功；从公网执行 `nc -z -w 5 38.60.156.234 5432` 应失败；`https://dev-archery.aibaba.asia` 应显示 Archery 登录页。生产：在本机执行 `nc -z -w 5 10.73.151.250 5432` 应成功；从公网执行 `nc -z -w 5 130.94.24.117 5432` 与 `nc -z -w 5 130.94.24.117 9123` 应失败；`https://archery.aibaba.asia` 应显示 Archery 登录页。

### 2.11.1 Monitor 监控服务入口

自研的 Monitor 监控服务与 Archery 用同一种方式经 Caddy 对外：Caddy 用 HTTPS 对外，经本环境专用内网以 HTTP 转发，转发时保留原始 `Host`，并带上 `X-Forwarded-Proto: https`。入口对公网开放，不限制来源 IP，访问控制依赖 Monitor 自身的登录。

1. 以 `deploy` 在运行 SaiFlow 的服务器上编辑 `/opt/saiflow/.env`（保持权限 600），开发/测试环境的值如下：

   ```bash
   MONITOR_HOST=dev-monitor.aibaba.asia      # DNS 须指向本机公网 IP；与下一行同时设置或同时留空
   MONITOR_UPSTREAM=172.16.1.185:18080       # Monitor 的内网 IPv4:端口（dev-saiflow-02）
   ```

   生产环境：域名 `monitor.aibaba.asia` 已配置，但 Monitor 尚未部署，两项暂时留空（不生成站点）。Monitor 部署后设置 `MONITOR_HOST=monitor.aibaba.asia`，`MONITOR_UPSTREAM` 填它的内网 IPv4:端口；与 SaiFlow 同机时用本机内网地址（`10.73.151.250`），不能用 `127.0.0.1`，端口也不能发布在 `0.0.0.0`（原因同 §2.11）。

   部署会校验 `MONITOR_UPSTREAM` 必须是内网（私有）IPv4 加端口，否则在改动任何服务之前停止。
2. 运行一次 `Deploy`。部署会把 `compose.monitor.yaml` 写入 `.env` 的 `COMPOSE_FILE`。
3. Monitor 若会生成自身的绝对地址、校验来源或使用安全 Cookie，应按 `Host` 与 `X-Forwarded-Proto` 判断，或把 `https://dev-monitor.aibaba.asia`（生产为 `https://monitor.aibaba.asia`）配置为外部地址（Monitor 的配置不在本仓库内）。
4. 验证：`https://dev-monitor.aibaba.asia` 应显示 Monitor 的页面，证书校验通过；从公网执行 `nc -z -w 5 38.60.254.45 18080` 应失败。

### 2.11.2 MRP 测试环境入口

MRP 是独立的产品（仓库 `aibaba-go/mrp-monorepo`），测试环境与 SaiFlow 共用 `dev-saiflow-01`，部署在 `/opt/mrp`，有自己的数据库和容器。它只发布在本机内网地址 `172.16.1.151:18090`，由 SaiFlow 的 Caddy 提供 HTTPS 并转发，方式与 Monitor 相同。生产环境不使用这个入口。

1. 以 `deploy` 编辑 `/opt/saiflow/.env`（保持权限 600）。两个域名写在同一行，必须加引号：

   ```bash
   MRP_HOST="dev-mrp-app.aibaba.asia, dev-mrp-admin.aibaba.asia"   # DNS 须指向本机公网 IP；与下一行同时设置或同时留空
   MRP_UPSTREAM=172.16.1.151:18090                                 # MRP 的内网 IPv4:端口
   ```

2. 运行一次 `Deploy`。部署会把 `compose.mrp.yaml` 写入 `.env` 的 `COMPOSE_FILE`，并重建 Caddy，期间所有站点会中断几秒。
3. 验证：两个地址显示 MRP 的页面，证书校验通过；从公网执行 `nc -z -w 5 38.60.156.234 18090` 应失败。

### 2.12 Stripe 自动续费与客户门户（ADR-015）

- 本环境服务器 `/opt/saiflow/.env` 只配置 `STRIPE_SECRET_KEY` 与 `STRIPE_WEBHOOK_SECRET`（权限 600），仅 API 容器接收；不设置 `STRIPE_MODE`，不把密钥放到前端变量、日志或仓库。改后由授权维护者重新创建 API 容器。任一项缺失时在线入口隐藏，配置、下单与通知返回 503，线下申请照常可用。
- Stripe 通知目标为本环境 API 域名下的 `/api/v1/payments/stripe/webhook`，订阅 `checkout.session.completed`、`checkout.session.async_payment_succeeded`、`checkout.session.async_payment_failed`、`checkout.session.expired`、`invoice.paid`、`invoice.payment_succeeded`、`invoice.payment_failed`、`invoice.payment_action_required`、`customer.subscription.created`、`customer.subscription.updated`、`customer.subscription.deleted`、`charge.refunded`、`charge.dispute.created`；使用该通知目标的签名密钥，不能把测试与正式目标的密钥混用。
- 每个 Payment Link 只含一个 active 月付或年付 recurring Price（interval count 1），固定数量 1，关闭可变数量。服务器创建绑定租户 Customer 的订阅 Checkout；回跳只使用本环境 `web_pc_origin` 下的 `/billing/return?session_id={CHECKOUT_SESSION_ID}`，取消返回 `/plans`，不依赖共享链接的回跳设置。
- 当前 Stripe 账户必须有 active 默认客户门户配置：启用账单历史与支付方式管理；取消为周期末（at_period_end）、不按比例计费（none）；禁用 subscription update。后台显示就绪状态与原因，不自动修改 Stripe 配置；门户未就绪时阻止新购买与门户跳转，历史查询和未设价线下申请仍可用。
- 后台“套餐目录”分别配置四档的月 / 年链接，可替换或清空。测试链接可以共用且金额、币种不限；正式链接须为 THB 且与对应周期价格一致，改价后应替换链接。订单保存旧快照，不能用换链接改变已有订单。
- 后台“支付订单”核对通知遗漏、延迟到账或异常；处理说明必填。退款与争议不自动撤销套餐，需要管理员按实际收款结果处理。返回页查询不会开通订阅。
- 本地模拟与验签测试不等于真实 Stripe TEST 已交付；真实测试付款、外部配置修改及 TEST / Production 发布须另行授权。迁移 0035 在存在自动续费关系或订阅模式订单时拒绝降级；回滚必须兼容新数据库及已有扣款关系，不能恢复旧的新建一次性付款入口。

### 2.13 发票与收据 Dashboard（ADR-016）

首次部署含迁移 0036、0037 的版本后，在该环境执行：

1. 各组织 owner 在"组织"页填写本组织税号；没有税号时单据方向均为未知，不计入金额。
2. 把部署前已有的正式发票与收据纳入统计（迁移只建表，不处理历史单据）：

   ```bash
   docker compose exec -T saiflow-be-api python -m app.cli report-rebuild            # 全部；可重复执行
   docker compose exec -T saiflow-be-api python -m app.cli report-rebuild --failed   # 只处理失败、尚未整理或仍按旧映射整理的
   docker compose exec -T saiflow-be-api python -m app.cli report-rebuild --tenant <组织 ID>
   ```

   输出各状态的数量；有 `FAILED` 时退出码为 1，后端日志含任务 ID。未执行时，这些单据会出现在 Dashboard 的"待处理 → 整理失败"。
3. 抽查一个组织：支出、销售与应付应收的合计对照原单据。

- 顺序不限：先整理后填税号也可以，填写税号时会重新判断方向。人工指定的方向、往来方、付款记录在重新整理时保留。
- 平台 admin 修改系统模板的报表映射时，会在同一请求中重新整理所有组织的相关单据；单据很多时请求可能超时，但处理会继续。中断时用 `--failed` 补齐。
- 旧的演示 Dashboard 与构建开关 `VITE_DEMO_DASHBOARDS` 已移除，不需要配置。

## 3. 部署

部署方式（branch-deploy-flow）：

- **测试环境（自动）：** 功能分支或 worktree 分支合并到 `develop` 并推送后，`CI` 的全部检查通过、且该提交仍是 `develop` 的最新提交时，`CI` 的最后一个 job `deploy-test` 自动把它部署到 `test`。`develop` 上 CI 未通过，或已有更新的提交，就不部署。
- **测试环境（手动重新部署）：** Actions → `Deploy` → Run workflow，选择分支 `develop`、目标 `test`。部署的是 `develop` 的最新提交；要回滚测试环境，在 `develop` 上回退（`git revert`）后推送，由自动部署完成。
- **生产环境（只能手动）：** 把 `develop` 合并到 `release` 并推送（只运行 CI，不部署）；CI 通过后，Actions → `Deploy` → Run workflow，选择分支 `release`、目标 `production`。热修复也先修 `develop`，再合并到 `release`。

手动部署的步骤：

1. 确认要部署的提交在 GitHub Actions 的 `CI` 中已通过。
2. Actions → `Deploy` → Run workflow，选择分支和目标：`develop` → `test`，或 `release` → `production`。默认 `test`；正式发布须显式选择 `production`。
3. 工作流依次：检查分支（`test` 只允许 `develop`，`production` 只允许 `release`，不符即停止）→ 检查 CI 结果（未通过即停止）→ 构建并推送所选目标的 4 个镜像 → 复制 Compose 与脚本到目标服务器 `/opt/saiflow` → 拉取镜像、数据库迁移、重启服务 → 核对数据库端口只发布在 `.env` 的 `DB_BIND_IP` 上（未配置时不发布）→ 检查所选环境三个地址的健康检查与版本 → 确认 5432 端口从公网不可连。
4. 结果见该次运行的 Summary；任何一步失败，工作流即为失败。不同环境分别串行部署，互不更新另一环境的服务。

推送到 `develop` 以外的分支、推送到 `release`、开 PR 或在 PR 上推送提交，都**不会**触发部署；自动部署只部署到 `test`，从不部署到 `production`。

### 3.1 数据库账号

| 账号 | 用途 | 口令（`.env`） |
|------|------|------|
| `POSTGRES_USER`（`saiflow_admin`） | 数据库超级账号：建账号、备份 | `POSTGRES_PASSWORD` |
| `saiflow_v3_migrator` | 拥有 schema `saiflow_v3` 中的全部表，只用于执行数据库迁移 | `DB_MIGRATE_PASSWORD` |
| `saiflow_v3_app` | 后端运行时使用；只能读写数据，不能改表结构，操作日志只能读取与追加 | `DB_PASSWORD` |
| `saiflow_v3_query` | 两个独立查询服务；读取接入配置，只能写配额、调用记录及心跳，不能修改业务表；连接上限 20 | 可选 `QUERY_DB_PASSWORD`；未配置/留空使用 `SYNC_DB_PASSWORD` |

每次部署在迁移前运行 `db-roles.sh`：建立或更新迁移账号，并把表的所有者转给它（可重复执行）。`.env` 缺少 `DB_MIGRATE_PASSWORD` 时部署在任何改动之前失败，正在运行的版本不受影响。

**2026-11-04 之前初始化的服务器**需在部署 `harden-identity` 之前补一行（以 root 执行一次）：

```bash
cd /opt/saiflow && echo "DB_MIGRATE_PASSWORD=$(openssl rand -hex 24)" >> .env
```

### 3.2 同步库与专用账号（FR-ENTRY-010/011/012）

默认同步库为 `saiflow_sync`，写入账号为 `saiflow_sync_writer`。部署前由环境维护者生成独立口令，将 `SYNC_DB_PASSWORD` 设置在对应 TEST / Production 环境的 GitHub Secrets 与服务器 `/opt/saiflow/.env` 中；工作流不会自行覆盖服务器口令。此变量只供 `db-roles.sh` 建立账号，不注入应用容器。未设置时部署跳过默认同步库；需要使用数据同步时必须先配置它。

部署后，平台管理员在“数据同步 › 同步库”中点击“使用默认同步库”，填写同一口令，测试连接并保存。应用以 `DATA_SOURCE_KEY` 加密保存连接口令；密钥不得随意更换。之后选择模板、目标表及预设，完成字段映射或 SQL 配置、试运行后启用规则。没有启用的同步库时确认流程仍正常运行。

**增加同服务中的同步库：** 以服务器数据库管理员执行以下命令，替换示例库名、账号名；使用小写字母、数字与下划线命名，且不要复用其他同步库的账号。口令从交互输入经环境传入，不放进命令参数或 shell 历史。

```bash
cd /opt/saiflow
read -r -s -p '同步库口令: ' SYNC_DB_PASSWORD
export SYNC_DB_PASSWORD
docker compose exec -T -e SYNC_DB_PASSWORD postgres sh -c \
  'psql -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d saiflow -v sync_db=invoice_export -v sync_user=invoice_export_writer' < sync-db.sql
unset SYNC_DB_PASSWORD
```

也可在具备 `psql` 的服务器管理环境中，以同样的 `SYNC_DB_PASSWORD` 环境变量运行 `psql -v sync_db=invoice_export -v sync_user=invoice_export_writer -f sync-db.sql`，明确指定超级账号与管理库。账号只允许连接自己的库，允许 TEMP 与表的 DML，不允许 CREATE；业务库和其他同步库均禁止 PUBLIC 连接。

**目标表：** 由 DBA 以 `POSTGRES_USER` 在对应库执行建表 SQL。界面“生成建表 SQL 建议”仅生成文本，不执行 SQL。默认放在 `public`；模板脚本会授权现有表及以后由该 DBA 账号创建的表。其他 schema 需额外授权，例如（在目标库执行，替换实际账号名）：

```sql
CREATE SCHEMA export_data;
REVOKE CREATE ON SCHEMA export_data FROM PUBLIC;
GRANT USAGE ON SCHEMA export_data TO invoice_export_writer;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA export_data TO invoice_export_writer;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA export_data TO invoice_export_writer;
ALTER DEFAULT PRIVILEGES FOR ROLE saiflow_admin IN SCHEMA export_data
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO invoice_export_writer;
ALTER DEFAULT PRIVILEGES FOR ROLE saiflow_admin IN SCHEMA export_data
  GRANT USAGE, SELECT ON SEQUENCES TO invoice_export_writer;
```

**下游只读账号：** 供下游直接连库的场景，由 DBA 单独创建 LOGIN 账号并安全设置口令，再授予目标库 CONNECT、schema USAGE 和表 SELECT；下游直连不要复用同步写入账号。SaiFlow 自身的查询 API 默认使用同步写入账号的只读会话，不需要此账号（见 §3.3）。示例（在 `invoice_export` 中执行）：

```sql
CREATE ROLE invoice_export_reader LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE
  NOREPLICATION NOBYPASSRLS CONNECTION LIMIT 3;
GRANT CONNECT ON DATABASE invoice_export TO invoice_export_reader;
GRANT USAGE ON SCHEMA public TO invoice_export_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO invoice_export_reader;
ALTER DEFAULT PRIVILEGES FOR ROLE saiflow_admin IN SCHEMA public
  GRANT SELECT ON TABLES TO invoice_export_reader;
ALTER ROLE invoice_export_reader SET default_transaction_read_only = on;
ALTER ROLE invoice_export_reader SET statement_timeout = '10s';
```

`saiflow_admin` 应替换成实际 `POSTGRES_USER`。各库共享 PostgreSQL 实例的 CPU、内存与磁盘；下游必须限制连接数和查询耗时。同步库不发布端口。其他服务器的同步库须先加入 `DATA_SOURCE_ALLOWED_HOSTS`，使用 SSL，且由该服务器所有者备份。

### 3.3 同步数据查询 API（FR-ENTRY-016～027，ADR-013）

1. `QUERY_DB_PASSWORD` 无需另行配置：对应服务器的 `/opt/saiflow/.env`（权限 600）已有 `SYNC_DB_PASSWORD` 时，部署自动将其作为受限业务库查询角色 `saiflow_v3_query` 的口令，并通过 `DB_PASSWORD` 注入两个查询服务。同步库目标查询仍默认使用界面保存的同步写入账号；writer 本身仍不能连接业务库。需凭据隔离时可显式配置 `QUERY_DB_PASSWORD`，其优先于同步库口令；两者均为空才设为 NOLOGIN 并返回不健康。共用口令泄露也可用于登录查询角色；轮换同步库口令后须重新部署查询副本。`SYNC_READER_PASSWORD` 可选，只在需要独立只读账号时用于建账号，不注入任何应用容器。应用管理密钥与同步库口令均使用既有 `DATA_SOURCE_KEY` 加密；不可随意更换该主密钥。
2. 部署时 `db-roles.sh` 建立业务查询角色 `saiflow_v3_query`。查询默认使用同步库的同步写入账号：连接设为默认事务只读，每次查询在只读事务内执行，SQL 只由已校验的查询配置生成 SELECT。写入账号连接上限为 17（同步 5，两个查询副本 12）。同时为默认同步库建立可选的 `saiflow_sync_reader`（连接上限 12，默认事务只读，语句超时 15 秒，只授予 CONNECT、schema USAGE 与表 SELECT）；未设 `SYNC_READER_PASSWORD` 时为 NOLOGIN。
3. 同步库无需另配只读账号即可发布与查询。如需由数据库权限而非只读会话保证查询不写数据，平台管理员可在“数据同步 › 同步库”填写独立只读账号（如 `saiflow_sync_reader` 与同一 `SYNC_READER_PASSWORD`），执行检查后保存；口令留空表示保留原值，不回显明文。填写为写入账号本身时视同未配置。使用 `sync-db.sql` 时账号名为 `<同步库名>_reader`。非 `public` schema 由 DBA 另外授予 USAGE、现有及未来表 SELECT。
4. 在同步规则页完成查询配置并发布，再到“接入应用”按“租户 + 规则”成对授权。下游请求 `APP_HOST` 下的 `POST /api/integration/v1/query`，Header 为 `appid`、`appSecret`；调用的是目标表当前存量，不触发重新抽取或同步。
5. `saiflow-be-query-1`、`saiflow-be-query-2` 使用同一后端镜像，通过业务 PostgreSQL 共享限流与并发租约；Caddy 按轮询转发并主动检查 `/api/integration/healthz`。单副本失效后，健康检查剔除该副本，另一副本继续服务；在剔除前少量请求可能失败。两个副本仍在同一台 VPS，**不属于主机级高可用**；业务库或目标库故障仍影响查询。
6. “查询监控”分别查看副本心跳、目标库可达性与同步积压。同步积压不代表查询失败，也不表示数据已追平。调用元数据默认保留 30 天，查询服务自动分批清理；查询结果、凭据、连接串不写调用日志。Caddy 访问日志删除 `appid`、`appSecret` Header。

上述配置与代码需经过授权的 TEST 发布验证后再交付生产；不能把本地验证视为已部署。

## 4. 回滚

- **推荐：** 用 `git revert` 提交一个撤销问题改动的新提交，等 CI 通过后再运行 `Deploy`（工作流总是部署所选分支的最新提交）。
- **紧急：** 在 VPS 上以 `deploy` 把 `/opt/saiflow/.env` 中的 `IMAGE_TAG` 改回上一个 sha，然后 `cd /opt/saiflow && docker compose up -d`。数据库迁移不会自动回退；含迁移的版本回滚前先确认迁移可逆。
- **0036、0037 的回退：** 删除报表汇总、往来方、付款记录与模板报表映射；只要已有任何付款记录就主动拒绝执行。预置的 Receipt 模板保留。需要回到旧版本时只回滚镜像：旧镜像不读这些表，重新升级后执行 `report-rebuild --failed` 补齐期间确认的单据。
- **0020 的回退：** 把后台已保存的引擎 `google_docai` 改回 `google_vision`，并恢复 Vision 的健康记录约束。只要已有任何 Document AI 识别结果就主动拒绝执行，不会删除识别结果。需要回到旧版本时一般只回滚镜像：旧镜像不认识 Document AI，会只用 TextIn；回滚期间不要在旧后台把主引擎选为 Google Cloud Vision（数据库已不再接受它的健康记录，识别会失败）。
- **0009 的回退：** 删除识别相关的表与两个系统模板。只要还有任何上传文件记录就主动拒绝执行，不会删除原件或识别结果。需要回到旧版本时只回滚镜像；旧镜像没有识别服务，先执行 `docker compose stop saiflow-be-ocr`。
- **0008 的回退：** 删除 OCR 与大模型配置七项（已修改的值随之丢失，重新升级后恢复为默认值）。需要回到旧版本时一般只回滚镜像，不必回退数据库。
- **0006 的回退：** 有任何通知或提醒记录时主动拒绝执行，不会删除通知。需要回到旧版本时只回滚镜像。
- **0004、0005 的回退：** 已有组织时，0004 的回退会因约束失败并整体撤销；0005 的回退在有任何订阅、免费额度、预占或申请记录时主动拒绝执行（上线时已为现有租户补开通订阅，所以 dev 与生产环境都会拒绝），不会删除计费数据。需要回到旧版本时只回滚镜像。
- **不要把数据库回退到 0003 之前：** `alembic downgrade` 到 0003 以下会收回应用账号的全部数据权限，而表仍属迁移账号，后端将无法读写，只能再用 `db-roles.sql` 与手工授权补救。需要回到旧版本时，只回滚镜像（上一条），数据库保持在当前版本；0003 之后的迁移只增加表与权限，旧镜像照常可用。

## 5. 备份与恢复

- **自动：** 每天 03:00（曼谷时间）导出实例中的业务库和全部同步库（排除 `postgres` 与模板库），每库一份 `<库名>-<UTC>.dump`；本地 `/opt/saiflow/backups/` 保留 7 天，同时复制到备份桶（30 天）。单库导出失败仍继续其他库，整个运行以失败结束并列出失败库。查看结果：`journalctl -u saiflow-backup.service`。
- **手动运行：** `sudo systemctl start saiflow-backup.service`。
- **恢复演练：** `bash /opt/saiflow/restore-check.sh /opt/saiflow/backups/<文件>.dump`，也可一次传入同一批次的多份 dump。恢复到隔离容器中的临时数据库；业务库检查迁移版本，同步库检查完整恢复成功，不影响正在运行的数据库。同步库演练跳过原账号 ACL，真实恢复时应保留 ACL 并先创建相应账号。
- **真正恢复（数据丢失时）：** 以 `deploy` 在 `/opt/saiflow` 中执行：

  ```bash
  docker compose stop saiflow-be-api saiflow-be-ocr saiflow-be-reminders saiflow-be-sync
  # 用户名在容器内展开（单引号），文件从宿主机经标准输入传入
  docker compose exec -T postgres sh -c 'pg_restore -U "$POSTGRES_USER" -d saiflow --clean --if-exists --exit-on-error' < backups/<文件>.dump
  docker compose start saiflow-be-api saiflow-be-ocr saiflow-be-reminders saiflow-be-sync
  curl -s https://saiflow-app.aibaba.asia/api/v1/health
  ```

  本地没有可用备份时，先从备份桶下载到 `backups/`。

## 6. 常用检查

```bash
cd /opt/saiflow
docker compose ps
docker compose logs --tail 100 saiflow-be-api
docker compose logs --tail 20 saiflow-be-reminders
curl -s https://saiflow-app.aibaba.asia/api/v1/health
docker compose exec -T saiflow-be-api python -m app.cli audit-verify   # 操作日志是否被改动
```

## 7. 测试环境边界

- 测试 PostgreSQL 从空库迁移，不恢复生产业务数据；仅保留平台管理员账号供后台登录，不复制客户账号或管理员会话，不改变管理员密码。`.env` 中 `POSTGRES_VOLUME=saiflow_test_pgdata`，生产默认 `saiflow_pgdata`；旧生产卷不挂载到测试服务，迁移备份/原卷仅用于回滚，最终清理由负责人确认后进行。
- 暂时共用既有业务桶 `saiflow-docs-dev`，不改生产原件路径，不删除生产对象。测试库没有生产对象引用；测试文件采用应用既有随机对象名称，不从生产库导入引用。
- `OCR_WORKER_ENABLED=false`、`REMINDERS_ENABLED=false`；测试清空 SMTP、LINE 实际频道凭据以及付费 OCR/LLM key。测试上传不代表识别流程可用；开启识别/清理前应使用独立测试桶和服务账号。
- 测试备份使用 `BACKUP_BUCKET=gs://saiflow-db-backup/test`，生产仍使用既有备份位置，避免同名备份相互覆盖。
- 独立测试 LINE 频道及 DNS 未配置时，不声称测试 LINE 登录或公网 HTTPS 可用。

## 8. 已知风险

- **单台服务器：** 数据库与全部服务在同一台机器上，宕机即全部不可用；磁盘损坏时只能从备份桶恢复（ADR-008）。
- **`deploy` 账号权限接近 root：** 它属于 `docker` 组，能运行任意容器。只允许密钥登录，私钥只在 GitHub Secrets 中；dev 阶段接受（B-1 决定 D9）。
- **GCP 服务账号密钥是长期凭据：** 只授予备份桶的新增与读取（上传工具需要读取权限），不能删除或覆盖已有备份；放在服务器上只有 `deploy` 可读的位置；需要定期轮换。
- **备份桶在境外**（新加坡），见 OQ-7；集中日志与告警（OQ-29）、VPS 上的静态加密（OQ-30）在投产前决定。

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 1.25.0 | 2026-12-30 | Product Engineering | `invoice-receipt-dashboards`：§2.13 填写组织税号与 `report-rebuild`，§4 迁移 0036、0037 的回退 |
| 1.24.0 | 2026-12-28 | Product Engineering | `mrp-entry`：§2.11.2 MRP 测试环境的 Caddy 入口（`MRP_HOST`、`MRP_UPSTREAM`） |
| 1.23.0 | 2026-12-24 | Product Engineering | §2.12 自动续费 Price、默认客户门户、发票通知与迁移 0035 的发布/回滚边界（ADR-015） |
| 1.22.0 | 2026-12-17 | Product Engineering | `monitor-entry`：§2.11.1 自研 Monitor 监控服务的 Caddy 入口（`MONITOR_HOST`、`MONITOR_UPSTREAM`）；生产在 Monitor 部署后启用 |
| 1.21.0 | 2026-12-14 | Product Engineering | §2.11 增加生产环境的 Archery 入口：单台服务器、内网 `10.73.151.250`、`archery.aibaba.asia` → `10.73.151.250:9123` |
| 1.20.0 | 2026-12-10 | Product Engineering | 增加 Stripe 双密钥、通知事件、返回占位符、逐档配置及迁移降级边界（ADR-014） |
| 1.19.0 | 2026-12-06 | Product Engineering | QUERY_DB_PASSWORD 改为可选，未配置时复用同步库口令；保留业务查询角色最小权限并说明共享口令风险 |
| 1.17.0 | 2026-12-06 | Product Engineering | 查询默认使用写入账号的只读会话，独立 reader 可选；写入账号连接预算覆盖两个查询副本 |
| 1.16.0 | 2026-12-05 | Product Engineering | `sync-query-api`：独立查询角色与同步库 reader、双副本路由、界面配置与日志保留说明；非主机级高可用 |
| 1.15.0 | 2026-12-04 | Product Engineering | `branch-deploy-flow`：§3 写明 develop 自动部署 test、手动部署按目标限制分支（test←develop，production←release）与测试回滚方式 |
| 1.14.0 | 2026-12-04 | Product Engineering | `db-intranet-access`：§2.11 内网访问与 Archery 入口；部署核对数据库发布地址；`COMPOSE_FILE` 由部署写入；发布分支改为 `develop`（`chore/ai-workflow-v2` 已废弃） |
| 1.13.0 | 2026-12-03 | Product Engineering | `result-sync-db`：同步库账号模板、配置步骤、下游只读授权、全库备份与多库恢复演练 |
| 1.12.0 | 2026-11-17 | Product Engineering | `promote-new-production`：测试域名由 `test-saiflow-*` 改为 `dev-saiflow-*`（旧机 `.env`、Caddy 路由与 GitHub test Environment 变量同步），生产域名与转发桥不变 |
| 1.11.0 | 2026-11-17 | Product Engineering | `promote-new-production`：生产/测试目标、Environment 凭据、目标隔离镜像标签、独立测试卷及共用桶限制、DNS 过渡转发说明；测试域名统一使用 `test-saiflow-*` 命名 |
| 1.10.0 | 2026-11-15 | Product Engineering | `docai-backup-engine`：§2.8 以 Document AI OCR 的四个变量取代 `GOOGLE_VISION_API_KEY`，补充 `asia-southeast1` 处理器与服务账号角色的一次性配置；§4 0020 的回退 |
| 1.9.1 | 2026-11-13 | Product Engineering | 后台账号连续 5 次输错口令的锁定时间改为 5 分钟（`line-result-table-admin-lock`，FR-SYS-019） |
| 1.9.0 | 2026-11-06 | Product Engineering | §2.10 每次部署自动整理 `secrets` 文件夹的所有者与权限（`secrets-perms.sh`）；备份密钥保持 `deploy` 所有，后端读不到 |
| 1.8.1 | 2026-11-06 | Product Engineering | §2.10 密钥文件夹与文件的所有者改为容器用户 uid 10001（原写法 `deploy` 所有导致容器 `Permission denied`，dev 环境首次配置时发现）；补充传文件与检查的命令 |
| 1.8.0 | 2026-11-06 | Product Engineering | §2.6 web-pc 改用同一 Provider 下单独的 LINE Login 频道（LINE MINI App 频道没有回调地址）：新增 `LINE_WEB_CHANNEL_ID`、`LINE_WEB_CHANNEL_SECRET`；GitHub 变量 `LINE_CHANNEL_ID` 填 web-pc 的频道 ID |
| 1.7.0 | 2026-11-06 | Product Engineering | B-3（`ocr-scan-flow`）：新增 §2.10 原件存储桶、服务账号与密钥位置、`DOWNLOAD_TICKET_SECRET`、识别服务 `saiflow-be-ocr`；§2.8 密钥现由识别服务使用；§4 0009 的回退 |
| 1.6.0 | 2026-11-06 | Product Engineering | B-5c：§2.6 web-pc 的 LINE 登录回调地址、`LINE_LOGIN_REDIRECT_URIS` 的值，以及打包用的 GitHub 变量 `LINE_CHANNEL_ID` 与 `LIFF_ID` |
| 1.5.0 | 2026-11-06 | Product Engineering | B-5b：§2.7 在后台修改本人口令；新增 §2.8 OCR 引擎与大模型的四个密钥变量（原 §2.8 提醒改为 §2.9）；§4 0008 的回退 |
| 1.4.0 | 2026-11-05 | Product Engineering | B-5a：§2.6 GitHub 变量 `LIFF_ID`、LINE OA 的 `register` 菜单链接与邀请链接格式 |
| 1.3.0 | 2026-11-05 | Product Engineering | B-2d：§2.8 提醒服务 `saiflow-be-reminders`（查看、立即检查、停用）；§4 0006 的回退；§5 恢复时一并停止提醒服务 |
| 1.2.1 | 2026-11-05 | Product Engineering | §4 补充 0004、0005 回退的说明 |
| 1.2.0 | 2026-11-04 | Product Engineering | harden-identity：§3.1 数据库账号（迁移账号与应用账号分离，新增 `DB_MIGRATE_PASSWORD`） |
| 1.1.1 | 2026-11-04 | Product Engineering | §2.6 发信失败原因说明；改 `.env` 后须重建后端容器 |
| 1.1.0 | 2026-11-03 | Product Engineering | B-2a：§2.6 LINE 登录与发信配置、§2.7 平台 admin 账号命令；§6 加操作日志检查 |
| 1.0.2 | 2026-11-03 | Product Engineering | 备份服务账号增加备份桶读取权限（`gcloud storage cp` 需要 `storage.objects.get`，首次备份演练发现） |
| 1.0.1 | 2026-11-03 | Product Engineering | LINE 小程序子域名改为 `saiflow-line2`（原名与之前调试地址冲突，负责人 2026-11-03） |
| 1.0.0 | 2026-11-03 | Product Engineering | 初版（B-1 `rebuild-skeleton`）：地址、一次性配置、部署、回滚、备份与恢复、风险 |
