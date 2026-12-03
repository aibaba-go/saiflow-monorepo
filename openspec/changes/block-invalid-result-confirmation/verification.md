# 确认前模板字段校验验证记录

## 验收结果

| 验收项 | 本地验证结果 |
|---|---|
| AC-FR-VERIFY-009-07 | 后端服务测试通过。将有效草稿替换为含无效发票日期和首行数量的候选值并确认，返回 422 `field_format_invalid`，按顺序给出两个字段路径；没有添加或刷新数据库记录，状态仍待核验。新增 FastAPI/PostgreSQL 接口用例，本地未配置 `TEST_DB_*`，未执行。 |
| AC-FR-VERIFY-009-08 | Web PC 和 LINE Mini 回归测试及本地 Chromium 走查通过。输入 `31/02/2026` 并确认时，先保存草稿，再拒绝确认；保留该值并停在原单据，标出并定位首个错误。改为 `2026-02-28` 后直接重试，Web 进入下一条待核验单据，LINE Mini 进入最终结果页。浏览器使用实际页面和模拟 API，LINE Mini 使用已有的本地开发登录。 |
| AC-FR-VERIFY-009-09 | 后端服务测试通过：数量 3、单价 100.00、识别金额 310.00 时仍可确认，响应保留计算值 300.00 的金额差异。两端 Chromium 走查均显示金额差异，修正格式后未被该提示阻止。现有 PostgreSQL 接口回归因本地未配置 `TEST_DB_*` 跳过。 |

## 回归与检查

- API：`NO_PROXY=localhost,127.0.0.1 python -m pytest -q`，1079 通过、979 跳过；定向验收为 2 通过、2 数据库用例跳过。改动的 Python 文件通过 Ruff。
- Web PC、LINE Mini：各自运行 `vitest run`，分别 331、447 通过；两端 `tsc --noEmit` 通过。
- OpenSpec 严格校验与 `git diff --check` 通过。
- 已自审：确认门控在任何版本或状态写入之前；草稿保存、权限/套餐/必填检查顺序及金额计算未变；两端消费确认响应的路径，不用旧警告拦截重试。未完成独立审查。
- 本地验收未连接真实 LINE 或 PostgreSQL 测试库。

## TEST 发布

- 发布提交：`1525f9d53bda9b7735dfd923dc17bb32c6a74e61`。[CI](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47059054102) 全部通过（含 PostgreSQL 集成门禁）；[Deploy](https://github.com/aibaba-go/saiflow-monorepo/actions/runs/47060232269) 目标为 `test`，成功完成。
- 发布后独立复核 Web PC、LINE Mini、管理站：首页均返回 HTTP 200，健康接口均报告 `status=ok`、`database=ok` 且版本与发布提交一致。功能验收待负责人在 TEST 操作。
- 未部署生产。
