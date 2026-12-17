# Proposal

## Why

2026-12-17，生产环境有 3 个识别任务失败，错误代码都是 `TEXTIN_ERROR_40431`。TextIn 在 HTTP 200 响应里返回了业务码 40431（文档中没有这个码，含义是解析引擎错误）。现有分类只把少数几个码视为服务层面的失败，其他码一律按内容层面处理。所以这几个任务没有重试，也没有改用备用引擎 Google Document AI OCR，直接失败了。另外，web-pc 和 LINE Mini App 只认识少数几个错误代码，这次失败只显示了通用提示“Something went wrong during recognition.”，用户不知道原因，也不知道下一步该怎么做。

同样的问题也出在余额不足（40003）和凭据无效（40101/40102）上。PRD §4.6 和 OQ-12 规定这类厂商问题算服务层面的失败（“超时、服务报错、厂商余额不足等”），`openspec/specs/recognition` 的 FR-OCR-021 也把“余额不足”列为可重试，但现在的实现把它们当成内容失败处理了。

负责人 2026-12-17 确认了两点：

- **分类：** 只有 TextIn 文档中列明的文件或内容问题码算内容层面的失败。其他所有码，包括未来新增或未写进文档的码，都算服务层面的失败。
- **展示：** 后端把失败原因归一为少量用户可读的原因代码。两端为每个代码提供 en/th/zh 文案。厂商原始代码只留给运维排查。

## What Changes

- **TextIn 失败分类（FR-OCR-021）：** 只有以下码算内容层面的失败：
  - 40004（参数错误）
  - 40301–40305（图片或文件类型、大小、尺寸、未上传）
  - 40422–40425（文件损坏、PDF 加密、页码范围、格式）
  - 40428（Office 转换失败）

  这些码不重试，不改用备用引擎，也不计入全局连续失败。其他 TextIn 码都算服务层面的失败，包括：
  - 40431、40003、40101/40102/40103、40007/40008、40306、500、50011/50012、50207
  - 未知码，以及非 JSON 响应

  服务层面的失败按现有规则处理：退避后重试，之后改用备用引擎，并计入全局连续失败。Document AI 的分类不变。
- **失败原因代码（新增 FR-OCR-029）：** 识别任务失败时，对外的 `error_code` 只取一个固定集合中的值：

  | 代码 | 含义 |
  |---|---|
  | `OCR_UNAVAILABLE` | 所有可用引擎都发生服务层面的失败，或没有可用引擎 |
  | `VENDOR_TIMEOUT` | 最后一次失败是厂商超时 |
  | `VENDOR_TRANSPORT` | 最后一次失败是连接失败 |
  | `OCR_CONTENT_FAILED` | 其余内容层面的失败 |
  | `OCR_FILE_UNSUPPORTED` | 文件类型、大小或尺寸不受支持 |
  | `OCR_FILE_CORRUPTED` | 文件损坏或无法转换 |
  | `OCR_FILE_ENCRYPTED` | PDF 设有密码 |
  | `FILE_MISSING` | 原件丢失 |
  | `FILE_NOT_READY` | 文件尚未就绪 |
  | `VENDOR_UNCERTAIN` | 重启后无法确定引擎结果 |
  | `OCR_INTERNAL_ERROR` | 系统内部错误，取代原 `WORKER_ERROR` |

  厂商代码（例如 `TEXTIN_ERROR_40431`、`DOCAI_ERROR_403`）和厂商消息只写入任务的错误信息字段，供运维排查，不出现在租户可见的接口响应里。升级前已保存厂商代码的任务，在接口返回时按同一规则换算为原因代码，数据库不改写。
- **两端文案（FR-SYS-128、FR-SYS-059）：** web-pc 的识别状态、核验页，以及 LINE Mini App 的识别进度页、结果页，为上表每个代码提供 en/th/zh 文案，并说明下一步该怎么做（稍后重试、换文件、去掉密码等）。遇到未知代码时显示通用原因，不显示厂商代码。

## Capabilities

### New Capabilities

无。

### Modified Capabilities

- `recognition`：FR-OCR-021 的 TextIn 内容失败码清单，以及“其他码都按服务失败处理”的规则；新增 FR-OCR-029（识别失败原因代码）。
- `web-pc`：FR-SYS-128 的失败原因按 FR-OCR-029 的代码以当前界面语言显示。
- `line-mini`：FR-SYS-059 的失败原因按 FR-OCR-029 的代码以当前界面语言显示。

## Impact

- **后端（`services/api`）：**
  - 修改 `app/ocr/engines.py`：TextIn 分类改为按内容码清单判断，并增加原因归一。
  - 修改 `app/ocr/worker.py`：写入原因代码，把厂商代码写入错误信息，`WORKER_ERROR` 改为 `OCR_INTERNAL_ERROR`。
  - 修改 `app/services/job_service.py`：返回任务时换算历史厂商代码。
  - 同步修改单元测试和集成测试（`tests/unit/ocr/`、`tests/integration/test_ocr_worker.py`、`test_engine_switching.py`）。
  - 无数据库迁移。`error_code` 在 OpenAPI 中是字符串，接口契约不变。
- **前端：** `apps/web-pc` 与 `apps/line-mini` 的 i18n（en/th/zh）和失败原因测试。
- **文档：** `docs/30-design/OCR-Pipeline.md` 增加失败分类与原因代码一节。
- **依赖：** 本变更在 `docai-backup-engine` 对 FR-OCR-021 的修改基础上继续修改，须在它归档之后归档。
- **运行影响：** 以前直接失败的 TextIn 账户和服务类错误，现在会重试并改用 Document AI。单份单据最多多等约 14 秒的退避时间，并会产生 Document AI 调用。

## 非目标（Non-goals）

- 不改重试次数、全局切换阈值、试探间隔，也不改调度或切换算法。
- 不改 Document AI 的错误分类，不改模板匹配和转换的错误代码（`PRIMARY_MISSING` 等），也不改后台模板样例的错误代码。
- 不回填或改写历史任务已保存的 `TEXTIN_ERROR_*`、`DOCAI_ERROR_*`、`WORKER_ERROR`。这些代码只在接口返回时按同一规则换算为原因代码。
- 不新增后台页面来查看任务的厂商错误详情；运维通过数据库或日志查看。
- 不调查或修复 TextIn 返回 40431 的原因本身，这需要与 TextIn 沟通确认。
