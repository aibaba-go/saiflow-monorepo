# 识别失败分类与原因代码验证记录

## 验收结果

| 验收项 | 测试 | 本地结果 |
|---|---|---|
| AC-FR-OCR-021-05 | `tests/unit/ocr/test_docai.py::test_classify_codes` | 通过。TextIn 40431、40003、40101–40103、40007、40008、50207、49999、-1、`"400"` 判为 service；40004、40301–40305、40422–40425、40428 判为 content；Document AI 分类不变。 |
| AC-FR-OCR-021-06 | `tests/integration/test_engine_switching.py::test_unlisted_textin_code_retries_then_docai` | 本地跳过（未配置 `TEST_DB_*`）；CI 50103424536 通过。 |
| AC-FR-OCR-021-07 | `tests/integration/test_engine_switching.py::test_textin_file_code_fails_once` | CI 50103424536 通过。 |
| AC-FR-OCR-029-01/02/03 | `tests/unit/ocr/test_failure_reasons.py`（56 项）；`tests/integration/test_ocr_worker.py::test_failure_reason_and_internal_vendor_code`、`test_failure_releases_reservation_once`、`test_unexpected_error_fails_the_job` | 单元映射全部通过。worker 写库用例 CI 50103424536 通过。 |
| AC-FR-OCR-029-04/05 | `tests/integration/test_ocr_jobs.py::test_failed_job_shows_reason_not_vendor_code` | CI 50103424536 通过。用例覆盖：历史码 `TEXTIN_ERROR_40431`、`TEXTIN_ERROR_40423`、`DOCAI_ERROR_403`、`WORKER_ERROR` 在详情和列表中分别返回 `OCR_UNAVAILABLE`、`OCR_FILE_ENCRYPTED`、`OCR_UNAVAILABLE`、`OCR_INTERNAL_ERROR`；响应不含厂商代码、处理器名或 `error_message`；库中原值不变。 |
| AC-FR-SYS-128-03/04 | `apps/web-pc/src/pages/ocr-upload.test.tsx`（en/th/zh × 11 个代码；`SOMETHING_NEW`） | 先红后绿，通过。 |
| AC-FR-SYS-059-02/03 | `apps/line-mini/src/features/scan/processing.test.tsx`（en/th/zh × 11 个代码；`SOMETHING_NEW`；059-02 断言改为新 zh 文案） | 通过。说明：line-mini 的 i18n 文案与 web-pc 用同一脚本一并更新，line-mini 的表驱动测试是在文案更新后才补写的，没有先看到失败。 |

## 接口泄露复核（任务 2.6）

- 对外输出 `ocr_jobs.error_code` 的只有 `app/services/job_service.py`（任务详情与列表），现经 `public_code()` 输出。
- `result_service` 输出的是 `TemplateMapping.error_code`，属于模板映射代码（如 `PRIMARY_MISSING`），不是识别厂商代码。
- 没有任何接口输出 `ocr_jobs.error_message`；接入应用查询服务和 OpenAPI 生成都不涉及这两个字段。
- `sample_worker` 使用独立的小写代码（如 `worker_error`），与本变更无关。
- 对 `services/api/app` 执行 `grep WORKER_ERROR`，只剩 `failure_reasons.py` 中的历史映射。

## 浏览器走查（任务 3.4）

- 方式：在本地启动 web-pc（5174）和 line-mini（5173，使用已有的本地开发登录）的 Vite 开发服务，`SAIFLOW_API_PROXY` 指向一次性的模拟 API（Node 脚本，走查后已从 `temp/` 删除），返回 `OCR_UNAVAILABLE` 与 `OCR_FILE_ENCRYPTED` 两个失败任务。
- web-pc 上传页的“识别状态”列表，以及 line-mini 两个任务的进度页，在 en、th、zh 下都显示对应文案并带下一步提示，例如 zh 显示“识别服务暂时不可用，请稍后重新识别。”和“该 PDF 设有密码，请去掉密码后重新上传。”。
- 页面文本中检索 `TEXTIN_ERROR_`、`DOCAI_ERROR_`、原因代码本身和 `ocrerr.`，均无结果。
- 限制：应用内浏览器没有可见视口，无法截图，结论依据页面 DOM 文本。没有连接真实后端或 PostgreSQL。

## 回归与检查

- API：`NO_PROXY= .venv/Scripts/python -m pytest -q`，1283 通过、1360 跳过（集成用例因本地未配置 `TEST_DB_*` 跳过）。运行时环境变量 `NO_PROXY` 中的 `[::1]` 会让 httpx 报 InvalidURL，因此置空。`ruff check .`、`ruff format --check .` 通过。
- Web PC：`tsc --noEmit` 通过，`vitest run` 28 个文件、386 通过；eslint 检查改动文件通过。
- LINE Mini：`tsc --noEmit` 通过，`vitest run` 39 个文件、481 通过；eslint 检查改动文件通过。
- `git diff --check` 通过。
- 设计文档：`docs/30-design/OCR-Pipeline.md` 升至 1.3.0，新增 §6.1，码表与 `TEXTIN_CONTENT`、`REASON_CODES` 一致。

## CI 集成用例（任务 2.3–2.5）

- 第一次推送 `018e4f8`：[CI 50100105224](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/50100105224) backend 失败，TEST 部署被跳过。
  - `test_ocr_worker.py::test_failure_releases_reservation_once` 仍用假代码 `FAKE_CONTENT`，按新规则归为 `OCR_UNAVAILABLE`。`9b97ddc` 改用 TextIn 内容码 40004。
  - `test_report_csv.py::test_same_scope_period_and_versions_as_the_view` 断言 CSV 全文不含 `"500"`，本次 `generated_at` 恰为 `…21.500850`，与本变更无关的偶发失败，未改动。
- 第二次推送 `9b97ddc`：[CI 50103424536](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/50103424536) 全部通过，backend 2623 通过。本变更相关用例全部通过：
  - `test_engine_switching.py`：`test_unlisted_textin_code_retries_then_docai[40431/40003/40101/50207/49999]`（021-06）、`test_textin_file_code_fails_once[40004/40302/40422/40423]`（021-07）。
  - `test_ocr_worker.py`：`test_failure_reason_and_internal_vendor_code` 7 项、`test_failure_releases_reservation_once`、`test_unexpected_error_fails_the_job`（029-01/02/03）。
  - `test_ocr_jobs.py::test_failed_job_shows_reason_not_vendor_code` 5 项（029-04/05）。

## TEST 发布

- 提交：`9b97ddc8ebedcec84a7b351c8133bf8f99bf5df7`（develop），由 CI 50103424536 的 `deploy-test` 自动部署，部署内 smoke-check 三站通过。
- 2026-12-18 复核 `/api/v1/health`：dev-saiflow-app、dev-saiflow-admin、dev-saiflow-line 均为 `status=ok`、`database=ok`、`version=9b97ddc…`。
- 健康检查不等于功能验收；真实 TextIn 失败场景与两端文案由负责人在 TEST 验收。未部署生产，未归档。
