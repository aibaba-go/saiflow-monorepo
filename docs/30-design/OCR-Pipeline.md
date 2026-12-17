---
doc_id: DES-004
title: "SaiFlow — OCR 与提取流水线"
type: design
status: active
version: 1.3.0
updated: 2026-12-17
owner: Product Engineering
source: "EPIC-01, EPIC-02, EPIC-08"
related: [DM-ExtractionPayload, DM-ConversionJob, DM-DocumentTemplate, DM-ExtractedField, DM-LineItem, NFR-PERF, NFR-I18N]
---

# SaiFlow — OCR 与提取流水线

> **注意（2026-11-02）：** 本文件是 v2 设计（Firestore、Cloud Functions、Cloud SQL 关系投影），已过时。v3 链路以 PRD §3.2 为准，存储与运行环境以 [`adr/ADR-008-vps-docker-hosting.md`](./adr/ADR-008-vps-docker-hosting.md) 为准；本文件在 B-3 `ocr-pipeline-v3` 中重写（ADR-006 §7）。

> 本设计将上传文件经 TextIn 转换为原始结构化 JSON，保存于 Firestore，并由 Cloud Functions 按已发布的文档格式模板转换为 Cloud SQL 的可核验关系数据。实现 EPIC-01、EPIC-02 与 EPIC-08。

## 1. 流水线阶段

```mermaid
flowchart LR
  A[Ingest] --> B[Preprocess]
  B --> C[Select Template]
  C --> D[TextIn API]
  D --> E[Firestore Raw JSON]
  E --> F[Cloud Functions Conversion]
  F --> G[Template Mapping]
  G --> H[Normalization]
  H --> I[Confidence & Validation]
  I --> J[Cloud SQL Projection]
  J --> K{Thresholds met?}
  K -->|Yes| L[Ready for verify]
  K -->|No| M[Flag needs_review]
  M --> L
```

| 阶段 | 用途 | 实现内容 |
|------|------|----------|
| **接收（Ingest）** | 接收文件、记录原件、创建 `DM-Document` | FR-UPLOAD-001..003、011 |
| **预处理（Preprocess）** | 矫正、倾斜校正、去阴影、降噪、裁剪 | FR-UPLOAD-006..009 |
| **模板选择** | 根据表单类型和已发布状态确定模板及其 TextIn 参数 | FR-TEMPLATE-006、FR-OCR-017 |
| **TextIn 调用** | 服务端提交预处理文件，获得供应商原始结构化 JSON | FR-OCR-017 |
| **原始载荷保存** | Firestore 以不可变版本保存 JSON、关联信息及处理状态 | FR-OCR-018 |
| **事件转换** | Firestore 创建事件触发 Cloud Functions；创建或更新转换任务 | FR-OCR-019/020 |
| **模板映射** | 使用 JSONPath 将载荷映射至规范字段和行项目 | FR-TEMPLATE-003/004 |
| **标准化** | 日期（含佛历）、数字、THB 货币 | FR-OCR-016、NFR-I18N-002 |
| **置信度与校验** | 每字段评分、必填检查、金额重算 | FR-OCR-012、013、015 |
| **关系投影** | 幂等写入 `DM-Document`、`DM-ExtractedField`、`DM-LineItem` 至 Cloud SQL | FR-OCR-019/020 |

### 接收阶段的客户端进度（FR-UPLOAD-010）

LINE Mini App 的上传为预检、内容传输、完成确认三段。内容传输使用 `XMLHttpRequest.upload.onprogress` 获取已发送字节比例；预检和后端存储、校验期间按文件大小与耗时估算，进度不回退且最多到 95%。完成确认成功才报告 100%；成功或失败都清除估算定时器。请求仍使用同源会话 Cookie、CSRF 请求头和统一 API 错误处理。

## 2. 输入、输出与存储边界

| 层 | 存储 | 内容 | 变更规则 |
|----|------|------|----------|
| 原件 | 私有 GCS | 上传原件及预处理派生文件 | 原件不可变 |
| 原始识别载荷 | Firestore | TextIn 全量 JSON、供应商请求标识、`document_id`、模板版本、处理状态 | 按载荷版本不可变 |
| 关系投影 | Cloud SQL | 文档、字段、行项目、转换任务、模板及核验数据 | 仅由幂等转换或授权核验操作写入 |

Firestore 不作为业务查询的权威关系库；Cloud SQL 不覆盖或修改原始 TextIn JSON。所有层均以 `document_id` 关联。

## 3. TextIn 调用与原始载荷（FR-OCR-017/018）

1. FastAPI 在服务器端从 Secret Manager 读取 TextIn 凭据和端点配置。
2. 系统选择已发布且启用的 `DM-DocumentTemplate`，取得其 TextIn 解析模板或服务参数引用。
3. FastAPI 将预处理后的文档提交至 TextIn，并在请求中记录 `document_id`、模板标识和请求时间。
4. 收到响应后，FastAPI 在 Firestore `extraction_payloads/{payload_id}` 创建新载荷；载荷包括完整 `raw_json`、`document_id`、`template_id`、`template_version`、`provider_request_id`、状态与时间戳。
5. 供应商错误、超时或无效响应不得创建成功载荷；系统记录失败状态并允许按 `NFR-REL` 重试。

浏览器不直接调用 TextIn，也不获取其凭据。TextIn 的数据跨境和区域合规须在 OQ-7 关闭后才可上线。

## 4. 模板映射与转换（FR-OCR-019/020、FR-TEMPLATE-003..006）

Cloud Functions 监听 Firestore 新建载荷事件。函数加载载荷记录的已发布模板版本，而不是读取“当前最新”模板，以确保重试和审计结果确定。

| 映射类型 | 规则 | 输出 |
|----------|------|------|
| 文档字段 | JSONPath → 规范 `field_key`，应用数据类型、必填与标准化规则 | `DM-Document` 与 `DM-ExtractedField` |
| 行项目 | 数组 JSONPath → 每个元素的列 JSONPath | 有序 `DM-LineItem` |
| 原始文本 | 保留 TextIn 返回的原始字符串 | `raw_text` |
| 置信度 | 使用供应商字段评分；无字段评分时标记为缺失并触发核验规则 | `confidence`、`needs_review` |

转换使用 `(document_id, payload_version)` 作为幂等键，并持久化 `DM-ConversionJob`。同一载荷的事件重放或重试只能更新同一个转换任务和该文档的投影结果，不能新增重复字段或行项目。模板校验仅允许受支持的 JSONPath、类型转换和标准化规则；不得执行用户提供的脚本、SQL 或网络请求。

## 5. 多语言、标准化与校验

> 标准化规则（FR-OCR-016）已实现：日期接受 `dd/mm/yyyy`、`dd.mm.yyyy`、`dd-mm-yyyy` 与 `yyyy-mm-dd`，佛历年份（≥ 2400）减 543，输出 `YYYY-MM-DD`；数字去掉千位分隔符、空白与 `฿`/`THB`/`บาท`，金额补足两位小数；文本去掉首尾空白；无法识别为该类型的值原样保留并给出“类型或精度不符”的提示（`ocr-ui-parity`）。

### 5.1 多语言（FR-OCR-011、NFR-I18N-001）

- TextIn 请求必须启用模板所需的泰语、英语和简体/繁体中文识别能力。
- 原始文字系统保留在 `raw_text`；标准化后的业务值保留在 `value`。
- 模板映射不得因文字系统不同改变规范字段名称。

### 5.2 标准化（FR-OCR-016）

| 数据 | 规则 |
|------|------|
| 日期 | 解析泰国佛历（พ.ศ.）和公历；输出 ISO-8601 `YYYY-MM-DD` |
| 数字 | 移除泰语千位分隔符；输出规范 decimal |
| 货币 | THB；`decimal(14,2)`；不得出现浮点漂移（NFR-DATA-004） |
| 文本 | 去除首尾空白；在 `raw_text` 中保留原文 |

### 5.3 金额校验（FR-OCR-013，已实现于 `ocr-ui-parity`）

- 参与校验的字段由模板字段的角色决定，不看字段名：明细列 `quantity`、`unit_price`、`line_discount`、`line_base`、`line_tax`、`line_total`；表头字段 `lines_total`、`discount`、`base`、`tax`、`grand_total`。
- 规则（容差 ±0.01 THB，只用十进制，不经浮点）：每行 数量 × 单价 = 行金额（有行折扣时跳过）、行未税额 + 行税额 = 行金额；明细合计 = Σ 行金额；未税额 = 明细合计 − 折扣；合计 = 未税额 + 税额。缺少字段或值无法解析时跳过该项。
- 不一致时只标记（字段路径、计算值、识别值）并在结果页提示，**不改值**，也不阻止确认；每次读取当前版本时重新计算。
- 字段置信度与低置信度标记（FR-OCR-012、015）为 P1，未实现。

## 6. 重试、重处理与批量处理

- 单份处理失败不会中止批次；失败载荷或转换任务记录错误代码和可重试状态。
- Cloud Functions 对瞬时错误可重试；重复 Firestore 事件必须保持幂等。
- 管理员发起重处理时，系统创建新的载荷版本或显式转换任务，不覆盖历史原始 JSON、模板版本或审计记录。
- Dataflow 不是默认路径，仅可用于获批的批量回填、高吞吐或重处理；必须使用同一映射组件、版本固定和幂等约束。

### 6.1 识别失败分类与原因代码（FR-OCR-021、FR-OCR-029）

**分类**（`app/ocr/engines.py` 的 `classify`、`TEXTIN_CONTENT`）：

- 文件或内容问题（content）不重试，也不切换备用引擎，不计入引擎健康。
- 其余都按服务故障（service）处理：先按每份文档的重试次数退避重试，再切换备用引擎，并计入健康计数。
- TextIn 业务码中，只有以下文件问题码算 content：40004、40301–40305、40422–40425、40428。其他 TextIn 码（包括 HTTP 200 里返回的 40431、40003、401xx、5xxxx，以及未知码）都算 service。
- Document AI 中，401、403、404、408、429、≥500、凭据错误、响应不可用、超时和连接失败都算 service；其余 HTTP 错误（如 400、413）和文档级 `DOCUMENT` 错误算 content。

**原因代码**（`app/ocr/failure_reasons.py`）：`ocr_jobs.error_code` 只写入下表中的代码。接口统一经 `public_code()` 输出，历史上的厂商代码在读取时换算，库中原值不改写。

| 代码 | 含义 |
|------|------|
| `OCR_UNAVAILABLE` | 识别服务不可用（TextIn 非文件码、Document AI 服务错误、未知代码） |
| `VENDOR_TIMEOUT` | 识别服务响应超时 |
| `VENDOR_TRANSPORT` | 无法连接识别服务 |
| `VENDOR_UNCERTAIN` | 中断后结果不确定（恢复流程判定） |
| `OCR_CONTENT_FAILED` | 内容无法识别（TextIn 40004、40305、40424、40425；Document AI content 类错误） |
| `OCR_FILE_UNSUPPORTED` | 文件类型或大小不支持（TextIn 40301–40304） |
| `OCR_FILE_CORRUPTED` | 文件损坏（TextIn 40422、40428） |
| `OCR_FILE_ENCRYPTED` | PDF 设有密码（TextIn 40423） |
| `OCR_INTERNAL_ERROR` | 系统内部异常（含历史 `WORKER_ERROR`） |
| `FILE_MISSING` | 原件丢失 |
| `FILE_NOT_READY` | 文件尚未就绪 |

- `ocr_jobs.error_message` 记录 `<厂商代码>: <消息>`（不超过 300 字符），仅供运维排查。它不经任何接口输出；Document AI 的消息不含厂商原文。
- 前端（web-pc、line-mini）按 `ocrerr.<代码>` 显示带下一步提示的文案；未知代码显示通用原因，不显示代码本身。

## 7. 性能目标（来自 NFR-PERF）

| 指标 | 目标 |
|------|------|
| 每张图像预处理 | ≤ 1 s（p95） |
| 单份文档端到端识别与转换 | ≤ 5 s（p95；不含人工核验） |
| 批量吞吐量 | ≥ 200 份文档/小时 |
| 字段准确率（V1.0 基线） | 样本集上 ≥ 85% |

## 8. 引擎抽象（ADR-002）

外部提取供应商位于稳定接口之后。默认适配器为 TextIn；替换供应商不应改变 Firestore 载荷边界、模板映射契约或 Cloud SQL 关系模型。

```text
interface ExtractionProvider {
  extract(file, templateParameters) -> RawExtractionPayload
}

interface ConversionService {
  convert(payloadId, templateVersion) -> ConversionResult
}
```

## 链接

- 需求：`docs/20-requirements/functional/EPIC-02-ocr-recognition.md`
- 模板配置：`docs/20-requirements/functional/EPIC-08-document-template-configuration.md`
- 数据模型：`docs/30-design/Data-Model.md`
- 测试样本：`thai-sample-forms-for-ocr/`

## 版本历史

| 版本 | 日期 | 作者 | 变更 |
|------|------|------|------|
| 1.3.0 | 2026-12-17 | Product Engineering | `ocr-failure-classification`：新增 §6.1 识别失败分类（TextIn 只有文件问题码不重试，其余重试并切换备用引擎）与原因代码表；`error_message` 仅供运维 |
| 1.2.0 | 2026-11-06 | Product Engineering | `ocr-ui-parity`：§5 标准化与金额校验按实现改写（模板字段角色、±0.01 THB、只标记不改值）；置信度标注为 P1 未实现 |
| 1.1.1 | 2026-10-18 | Product Engineering | 补充接收阶段上传进度：实际字节反馈与文件大小估算，完成确认后才报告 100%（FR-UPLOAD-010） |
| 1.1.0 | 2026-10-07 | Product Engineering | 改为 TextIn → Firestore → Cloud Functions → Cloud SQL 的模板化转换流水线 |
| 1.0.1 | 2026-10-02 | Product Engineering | 将人类可读内容翻译为简体中文 |
| 1.0.0 | 2026-09-10 | Product Engineering | 初始 OCR/提取流水线设计 |
