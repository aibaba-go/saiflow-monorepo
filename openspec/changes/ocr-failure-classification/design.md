# Design

## Context

动机见 proposal.md 的“Why”。本节只说明当前实现：

- [services/api/app/ocr/engines.py](../../../services/api/app/ocr/engines.py) 中的 `classify()` 对 TextIn 采用“服务码白名单”：只有 `TEXTIN_TRANSIENT`（408/429/458/459/30203/40306/-1）、HTTP 408/429/≥500 和 500–599 范围的码算服务层面的失败，其他码都算内容层面的失败。
- `error_code()` 把厂商码拼成 `TEXTIN_ERROR_<code>` / `DOCAI_ERROR_<code>`。`recognise()` 把它放进 `EngineFailure.code`，worker（[worker.py:273-276](../../../services/api/app/ocr/worker.py)）再把它写进 `ocr_jobs.error_code`。
- [job_service.py:215](../../../services/api/app/services/job_service.py) 把 `error_code` 原样返回给租户。
- 前端用 `ocrerr.<code>` 查文案，查不到就显示 `ocrerr.unknown`。三处调用：
  - web-pc：`UploadPage.tsx:30`、`VerifyPage.tsx:30`
  - line-mini：`ProcessingPage.tsx:21`，ResultPage 复用它
- `error_message` 列已存在，最长 300 字符，接口不返回它。

## Goals / Non-Goals

**Goals:**
- TextIn 分类改为“内容码黑名单”，规则集中在一处，便于对照厂商文档。
- 对外的失败原因只从 FR-OCR-029 的固定集合中取值，新任务和历史任务都一样。
- 运维仍能从 `error_message` 看到厂商代码，用于排查。

**Non-Goals:**
- 不改 `VerifyPage.tsx` 中模板转换的失败文案（`mapping.error`），它沿用自己的代码集。
- 不改 `sample_worker.py`，它已经有自己的 `OCR_UNAVAILABLE` / `OCR_FAILED` 归一逻辑。

## Decisions

### D1 TextIn 改为内容码黑名单

`TEXTIN_CONTENT = {"40004","40301","40302","40303","40304","40305","40422","40423","40424","40425","40428"}`。TextIn 的业务码在这个集合里就算 content，否则一律算 service。规则只看业务码，不再看 HTTP 状态。原因是 TextIn 的业务错误都通过 HTTP 200 加业务码返回，非 200 的响应本来就会被当作服务失败。`TEXTIN_TRANSIENT` 删除。

**HTTP 状态码兜底：** 如果 TextIn 返回非 2xx 的 HTTP 响应，但 body 里的业务码是 200，客户端会用 HTTP 状态码（例如 "400"）作为代码（`textin/client.py:290-298`）。这些代码不在内容码清单里，按服务失败处理。现有测试 `TextInAPIError("400", ..., http_status=400) → content`（`test_docai.py:224`）要改成 service。这符合负责人的决定：只有列明的文件问题码才直接失败。

- **备选方案：继续用白名单，只补 40431。** 否决。下次再出现未写入文档的码，同样的问题还会发生，负责人已选择黑名单方案。
- **风险：** 真正的内容问题如果用了未列明的码，会被白白重试并改用备用引擎。这会多花时间和一次 Document AI 调用，但结果只是另一个引擎也失败，或者恰好识别成功，不会产生错误数据。可以接受。

### D2 归一在写入时完成，读取时兜底

新增一个纯函数 `reason_code(engine_code: str | None, kind) -> str`，放在 `app/ocr/failure_reasons.py`。它把内部代码映射为 FR-OCR-029 的原因代码：

- `VENDOR_TIMEOUT`、`VENDOR_TRANSPORT`、`FILE_*`、`VENDOR_UNCERTAIN` 及其他已在集合内的代码，原样返回。
- `TEXTIN_ERROR_<c>`：
  - c ∈ {40301..40304} → `OCR_FILE_UNSUPPORTED`
  - c ∈ {40422, 40428} → `OCR_FILE_CORRUPTED`
  - c = 40423 → `OCR_FILE_ENCRYPTED`
  - c 为其他内容码 → `OCR_CONTENT_FAILED`
  - 其余 → `OCR_UNAVAILABLE`
- `DOCAI_ERROR_*`：kind 为 content 时 → `OCR_CONTENT_FAILED`，否则 → `OCR_UNAVAILABLE`。
- `WORKER_ERROR` → `OCR_INTERNAL_ERROR`。
- 其他无法识别的代码 → `OCR_UNAVAILABLE`。

**写入：** worker 遇到 `EngineFailure` 时，`error_code = reason_code(err.code, err.kind)`，`error_message = f"{err.code}: {err.message}"[:300]`。`run_once` 的兜底改写为 `OCR_INTERNAL_ERROR`。

**读取：** `job_service` 返回任务前调用 `public_code(stored)`。它与 `reason_code` 共用映射，用于换算历史记录（kind 未知时按代码推断）。对新任务来说这一步不改变任何值。

- **备选方案：只在读取时归一，存储保留厂商码。** 否决。那样 `error_code` 列会混入两类语义，运维和以后的报表都难以使用。
- **备选方案：写一个迁移，把历史数据改写成原因代码。** 否决。proposal 已明确不改写历史数据，而且读取时兜底的成本很低。
- **历史 DOCAI 代码的换算：** 历史记录里没有 kind，只能按代码推断，规则与 `classify()` 对 DocAIError 的判定一致：数字码为 401、403、404、408、429 或 ≥500 时推断为 service，其他数字码（如 400、413）推断为 content；`DOCUMENT` 推断为 content，`CREDENTIALS`、`RESPONSE` 等其余非数字码推断为 service。

### D3 引擎层保留厂商码

`EngineFailure.code` 仍然保存 `TEXTIN_ERROR_*` / `DOCAI_ERROR_*`，只在 worker 写库时归一。这样 `recognise()`、引擎切换测试和健康统计都不用改，`test_docai.py` 中对 `error_code()` 的断言也继续成立。

### D4 前端只补文案

两端 i18n 新增以下 key（en/th/zh 各一份）：

- `ocrerr.OCR_FILE_UNSUPPORTED`
- `ocrerr.OCR_FILE_CORRUPTED`
- `ocrerr.OCR_FILE_ENCRYPTED`
- `ocrerr.OCR_INTERNAL_ERROR`
- `ocrerr.FILE_NOT_READY`

同时改写 `OCR_UNAVAILABLE` 和 `VENDOR_*` 的文案，加上“请稍后重新识别”这样的下一步提示。`failureText` 的逻辑不变：已经是“认识的代码显示专属文案，不认识的显示 unknown”。

测试用一张“代码 → 文案”表：遍历 FR-OCR-029 的全部 11 个代码，断言三种语言的文案都存在，且都不等于 `ocrerr.unknown`。

## Risks / Trade-offs

- **[风险] 对外 `error_code` 的取值发生变化（新任务不再出现 `TEXTIN_ERROR_*`、`WORKER_ERROR`）。** → 缓解：接口 schema 仍为 `string`。已确认只有 web-pc 和 line-mini 读取这个字段，用于查文案。接入应用查询服务的接口不返回任务的 `error_code`（实现时用 grep 复核）。
- **[风险] 服务类错误改为重试后，单份最长耗时增加。** 重试次数为 3 时，退避合计 2+4+8=14 秒，再加上备用引擎的耗时。→ 这是 FR-OCR-021 原本就要求的行为，不另设上限。
- **[风险] 余额不足或凭据失效时，每份单据都会先在 TextIn 上重试，之后才全局切换。** → 达到全局切换阈值（默认 5）后会整体改用 Document AI，现有机制可以控制影响范围。
- **[取舍] 未知代码一律映射为 `OCR_UNAVAILABLE`。** 用户看到的是“服务暂不可用，请稍后重试”，对于偶发的未知内容问题，这个提示不够准确。但它不会诱导用户去换文件，而运维可以从 `error_message` 看到真正的代码。

## Migration Plan

- 无数据库迁移，按常规发布部署即可。
- 回滚：回滚镜像即可。回滚后旧代码会把新写入的原因代码原样返回，前端照常能显示，不需要清理数据。

## Open Questions

- TextIn 40431 的真实含义需要与 TextIn 确认。确认后如果它其实属于内容问题，只需在 `TEXTIN_CONTENT` 中加一项，规格不用改。
