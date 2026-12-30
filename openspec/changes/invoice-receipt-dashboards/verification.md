# invoice-receipt-dashboards 验证记录

日期：2026-12-30。分支 `feat/invoice-receipt-dashboards`（基于 `develop`，含已被取代的 `demo-dashboards-web-pc` 提交）。生产未部署；未归档。

## 本地检查

| 检查 | 结果 |
|------|------|
| 后端 `ruff check`、`ruff format --check` | 通过 |
| 后端完整测试（分九段，独占测试数据库） | 2,869 项通过，1 项因连接本机测试数据库超时失败（`test_docai_generic_built_by_llm`，发生在测试准备阶段）；单独重跑 3 次及所在文件 41 项全部通过 |
| `pnpm -r lint`、`pnpm -r test`、`pnpm -r build` | 无错误；api-client 5、ui 214、line-mini 490、web-admin 273、web-pc 431 项通过；三个应用均构建成功 |
| `openspec validate invoice-receipt-dashboards --strict` | 通过 |
| `check-no-secrets.sh`、`workflow-config.test.sh` | 通过（后者 34 passed） |

较早的一次完整运行有 2 项失败、1 项错误（同步查询与同步 worker 测试），当时同一数据库服务器上另有测试在运行；两个文件单独重跑 32 项全部通过，本变更未修改相关代码。

## 真实样本

样本为 4 份真实单据，不进入仓库；付费调用均经负责人同意。

| 检查 | 结果 |
|------|------|
| 3 张税务发票：真实 TextIn + DeepSeek | 单据号、日期、税号与金额全部正确；一处买方名称识别错字，按税号匹配不受影响 |
| 3 页收据：逐页识别（FR-OCR-030，AC-FR-TEMPLATE-015-02、03） | 25 行明细合计 1,837,425.00，折扣 137,806.88，合计 1,699,618.12，日期与买方税号正确，被遮挡的卖方税号为空。第 1、2 页用 `page_start` 取得，第 3 页用最终的拆页代码取得 |
| 上述真实识别结果 → 正式单据 → Dashboard → 付款 → 再次扫描 → 删除先前一份 → 导出 | 7 月支出 1,902,125.22；8 月 31 日应付 1,916,300.72（逾期 1–30 天 216,682.60）；付款后应付 1,699,618.12，再次扫描与删除后不变；导出合计一致 |
| 负责人核对样本合计（检查点 3） | 2026-12-30 确认 |

未完成：以最终代码对整份 3 页收据重新做一次从上传开始的真实识别。允许的付费调用已用完；可在 TEST 上传时一并验证。

## 界面走查

本机真实 API 与虚构数据（约 280 份单据）：总览、支出、销售、付款、待处理、往来方、组织税号、模板映射，以及在个人账号中打开 Dashboard。英文逐页走查；泰文、中文查看了 Dashboard、付款、待处理与合并往来方。负责人于 2026-12-30 看过三张 Dashboard（检查点 4）并要求修改个人账号提示（AC-FR-REPORT-024-04）。

性能：5 万份合成单据时主查询 0.28 秒，各接口约 2.4–2.8 秒（本机）。

## 需求与测试

每个 AC 编号都标注在对应测试中（`grep -r <AC 编号> services/api/tests apps packages`），下列除外：

| AC | 验证方式 |
|----|----------|
| AC-FR-TEMPLATE-015-02、03 | 真实样本（上表） |

主要测试文件：`services/api/tests/integration/test_business_*.py`、`test_document_payments.py`、`test_counterparties.py`、`test_template_report_mapping.py`，`services/api/tests/unit/business/`，`services/api/tests/unit/ocr/test_textin_pages.py`，`apps/web-pc/src/pages/dashboards.test.tsx`、`dashboard-actions.test.tsx`，`packages/ui/src/components/ReportMappingForm/`。

## 代码审查

合并前由 `/code-review`（high）审查 `97929df..HEAD`，发现 10 项，全部修复；后端各项先以测试复现（`test_business_review_fixes.py` 等）：

1. 往来方改名后，原名称的单据被另建为新往来方。
2. 本组织税号变更后，有付款的单据方向变为未知且无法在界面更正。
3. 收据再次扫描时漏识别发票号，被当作独立收据重复计入。
4. 无法识别的到期日使赊账收据显示为已付款；无法识别的 VAT 被计入不含 VAT 金额。
5. "เครดิต 30"等没有"天"字样的账期未识别。
6. 发票号栏中的"-"、"N/A"被当作发票号。
7. 上线前已有的单据未整理时没有提示。
8. 修改映射后整理中断，留下按旧映射计算的单据且没有提示。
9. 映射改为"不计入"再改回时，丢失旧模板版本的字段路径。
10. 最后一页的最后一行处理后，列表显示为空。

## 已知限制

- 收据日期印作泰文月份（如"29 ก.ย. 2569"）时无法识别为日期：缺单据日期的列入待处理，缺到期日的标为未注明到期日。
- 未扣减贷项通知单；非泰铢单据不计入（按需求）。
- 多页 PDF 每页一次 TextIn 调用。此前以 TextIn 识别的多页 PDF 可能只含第 1 页内容，不会自动重新识别。

## TEST 部署

负责人 2026-12-30 授权：检查通过后部署 TEST。结果待补。

## 生产

未部署，须负责人另行确认。
