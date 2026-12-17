# Tasks

> 实现按 SuperPowers 的 TDD 流程推进：先写会失败的测试，再改代码。plan 写在本目录的 `plan.md`，验证证据只写在 `verification.md`。

## 1. TextIn 失败分类（FR-OCR-021）

- [x] 1.1 在 `services/api/tests/unit/ocr/test_docai.py` 的 `test_classify_codes` 中补充参数化用例：
  - 40431、40003、40101、40102、40103、40007、40008、50207、49999、-1、"400"（http_status=400）期望为 service；
  - 40004、40301–40305、40422–40425、40428 期望为 content；
  - 原有的 `"400" → content` 用例改为 service。

  运行后确认新用例失败。
- [x] 1.2 在 `app/ocr/engines.py` 中用 `TEXTIN_CONTENT` 黑名单取代 `TEXTIN_TRANSIENT`（design D1），并更新模块 docstring 中的分类说明。验证：`pytest tests/unit/ocr/test_docai.py` 通过。
- [x] 1.3 在 `tests/integration/test_engine_switching.py` 中新增两组用例：
  - AC-FR-OCR-021-06：首选 TextIn 依次返回 40431、40003、40101、50207、49999 时，TextIn 调用 2 次（重试次数为 1）后改用 google_docai 并成功，TextIn 的 `consecutive_failures` 增加。
  - AC-FR-OCR-021-07：40004、40302、40422、40423 只调用 1 次，不调用备用引擎，健康计数不变。

  验证：在隔离测试库上运行该文件并通过（库不可用时在 verification.md 中注明待跑）。

## 2. 失败原因代码（FR-OCR-029）

- [x] 2.1 新增 `tests/unit/ocr/test_failure_reasons.py`，逐条覆盖 design D2 的映射表：
  - TextIn 文件码分到 `OCR_FILE_UNSUPPORTED`、`OCR_FILE_CORRUPTED`、`OCR_FILE_ENCRYPTED`、`OCR_CONTENT_FAILED`；
  - TextIn 其他码 → `OCR_UNAVAILABLE`；
  - DOCAI 的 content 与 service 两种情况，以及历史代码推断（与 `classify()` 一致：400、413、`DOCUMENT` → content；401、403、404、408、429、≥500、`CREDENTIALS`、`RESPONSE` → service）；
  - `WORKER_ERROR` → `OCR_INTERNAL_ERROR`；
  - 集合内的代码原样返回，未知代码 → `OCR_UNAVAILABLE`，`None` 仍为 `None`。

  确认测试失败。
- [x] 2.2 实现 `app/ocr/failure_reasons.py`，提供 `REASON_CODES`、`reason_code(code, kind)` 和 `public_code(stored)`。验证：`pytest tests/unit/ocr/test_failure_reasons.py` 通过。
- [ ] 2.3 在 `tests/integration/test_ocr_worker.py` 中补充断言，覆盖 AC-FR-OCR-029-01/02/03：
  - TextIn 40431 在没有备用引擎时：`error_code=OCR_UNAVAILABLE`，`error_message` 以 `TEXTIN_ERROR_40431` 开头；
  - 超时：`VENDOR_TIMEOUT`；
  - 40423：`OCR_FILE_ENCRYPTED`；
  - 意外异常：`OCR_INTERNAL_ERROR`（原第 234 行的 `WORKER_ERROR` 断言随之修改）。

  确认测试失败。
- [ ] 2.4 修改 `app/ocr/worker.py`：
  - `EngineFailure` 分支写入 `reason_code(err.code, err.kind)`，`error_message` 写入 `f"{err.code}: {err.message}"[:300]`；
  - `run_once` 的兜底代码改为 `OCR_INTERNAL_ERROR`。

  验证：2.3 的测试通过；`grep -rn WORKER_ERROR services/api/app` 无结果。
- [ ] 2.5 在 `tests/integration/test_ocr_jobs.py` 中覆盖 AC-FR-OCR-029-04/05：
  - 新任务的列表和详情响应中，不出现 `TEXTIN_ERROR_`、`DOCAI_ERROR_` 或厂商消息；
  - 直接在库中写入历史代码 `TEXTIN_ERROR_40431`、`TEXTIN_ERROR_40423`、`DOCAI_ERROR_403`、`WORKER_ERROR`，接口分别返回 `OCR_UNAVAILABLE`、`OCR_FILE_ENCRYPTED`、`OCR_UNAVAILABLE`、`OCR_INTERNAL_ERROR`，库中原值不变。

  然后在 `app/services/job_service.py` 中用 `public_code()` 输出 `error_code`。验证：该测试通过。
- [x] 2.6 复核没有其他接口泄露厂商代码：
  - 用 grep 检查 `ocr_jobs.error_code` 和 `error_message` 的所有读取点，包括 `result_service`、接入应用查询服务和 OpenAPI 生成；
  - 确认只有 `job_service` 对外输出 `error_code`，且没有任何接口输出 `error_message`。

  结论记录在 verification.md 中。
- [x] 2.7 在 `services/api` 下运行 `ruff check .`、`ruff format --check .` 和 `pytest tests/unit`，全部通过。

## 3. 两端失败文案（FR-SYS-128、FR-SYS-059）

- [x] 3.1 在 `apps/web-pc/src/pages/ocr-upload.test.tsx` 中新增表驱动测试（AC-FR-SYS-128-03/04）：
  - 对 FR-OCR-029 的 11 个代码，在 en/th/zh 三种语言下都能显示专属文案，且不等于 `ocrerr.unknown`；
  - `SOMETHING_NEW` 显示通用原因，页面不出现该代码。

  确认测试失败。
- [x] 3.2 在 `apps/web-pc/src/i18n/{en,th,zh}.ts` 中：
  - 新增 `ocrerr.OCR_FILE_UNSUPPORTED`、`OCR_FILE_CORRUPTED`、`OCR_FILE_ENCRYPTED`、`OCR_INTERNAL_ERROR`、`FILE_NOT_READY`；
  - 改写 `OCR_UNAVAILABLE`、`VENDOR_TIMEOUT`、`VENDOR_TRANSPORT`、`VENDOR_UNCERTAIN`、`OCR_CONTENT_FAILED`、`FILE_MISSING`，带上下一步提示（稍后重新识别、换文件、去掉密码、重新上传）。

  验证：3.1 的测试通过，`pnpm --filter web-pc test` 和 `typecheck` 通过。
- [x] 3.3 在 `apps/line-mini/src/features/scan/processing.test.tsx` 中新增同样的表驱动测试（AC-FR-SYS-059-03），确认失败后，按 3.2 的文案同步 `apps/line-mini/src/i18n/{en,th,zh}.ts`。验证：`pnpm --filter line-mini test` 和 `typecheck` 通过。
- [x] 3.4 启动本地开发服务，在浏览器中分别以 en、th、zh 打开 web-pc 识别状态列表和 line-mini 进度页，查看 `OCR_UNAVAILABLE`、`OCR_FILE_ENCRYPTED` 的失败任务，截图存到 `temp/`。验证：文案正确，页面不出现厂商代码；结论写入 verification.md。

## 4. 文档与收尾

- [x] 4.1 在 `docs/30-design/OCR-Pipeline.md` 中新增“识别失败分类与原因代码”一节：
  - TextIn 内容码清单；
  - 原因代码表；
  - `error_message` 仅供运维排查。

  同时升级版本号和版本历史。验证：文档中的码表与 `TEXTIN_CONTENT`、`REASON_CODES` 一致。
- [x] 4.2 创建 `verification.md`，按“AC → 测试 → 结果”记录各项检查。运行 `openspec validate ocr-failure-classification --strict` 并通过。

## Workflow follow-up

- 本变更修改的 FR-OCR-021 基于 `docai-backup-engine` 的版本，须在 `docai-backup-engine` 归档之后再归档。
- 部署到测试环境，并用真实 TextIn 余额不足或 40431 场景（能复现时）观察改用 Document AI 的情况；生产部署须另行获得负责人批准。
- 和 TextIn 确认 40431 的含义；如果它实际属于内容问题，只需在 `TEXTIN_CONTENT` 中加一项。
