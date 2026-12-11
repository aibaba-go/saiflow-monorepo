# 确认前校验模板字段实施方案

> 本方案在已授权范围内由主会话实施，各项先跑失败用例再修改生产代码。

**目标：** 模板值不符时拦截确认，两端保留草稿并定位首个错误；金额加总差异只提示。

**架构：** FastAPI 在现有确认门控中复用模板校验，返回 422 `field_format_invalid` 与 `structured.<path>`。客户端继续先保存草稿，从确认错误获取字段路径，不根据旧警告禁用确认。

**技术栈：** Python ≥3.12/FastAPI、React/TypeScript、pytest、Vitest。

**规格：** [FR-VERIFY-009](specs/results/spec.md)。

## 约束与审查重点

- 不改草稿保存、金额加总规则、自由格式、登录/注册、权限、并发、复核或现有接口路径；遵循 STD-005/006。
- 检查错误路径顺序与明细单元格、拒绝原子性、旧警告修正即提交、草稿不丢失，以及金额加总差异可确认。
- 确认错误文案提供英语、泰语、中文。

## 任务

1. 结果服务（AC-07、09）：在 `services/api/tests/unit/test_result_confirmation.py` 用真实保存服务验证错误日期及明细数量依序拒绝且不写入；正确字段带金额差异可确认。修改 `app/services/result_service.py` 的 `_gate`，保持注册、套餐、必填检查的顺序；草稿不调用该检查。保留 PostgreSQL 接口回归覆盖。
2. 两端核验（AC-08）：在 Web `ocr-verify.test.tsx` 和 LINE `final.test.tsx` 覆盖保存错误草稿、留页与滚动、使用新版本修正后进入下一个页面。由 Web `VerifyPage.tsx` 与 LINE `ResultPage.tsx` 处理 422 字段路径，使用现有字段标记，提供错误说明与滚动定位。
3. 运行后端和两端套件、类型检查与浏览器验收，按 AC 写入验证记录。未授权提交、归档或部署。
