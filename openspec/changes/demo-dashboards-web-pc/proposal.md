# Proposal

## Why

负责人于 2026-11-23 提出"总览 / 买方 / 卖方"三张固定 Dashboard 的原型（`saiflow-requirements/20261123-intent-report-buyer-seller`：`01-general-dashboard.png`、`02-buyer-role.png`、`03-seller-role.png`），用于向客户展示 PRD §3.4 场景 1（卖方）、场景 2（买方）、场景 3（管理层报表）的价值。生产数据分析（2026-12-23）表明真实数据尚不足以支撑这些页面：生产中仅有 32 份正式业务数据、唯一组织未填写税号、没有 PO / DN / GRN / SO 单据，且"支出 / 销售 / 其他"的自动分类与模板字段角色两项需求已被负责人暂缓。

为先让客户和团队在真实产品界面中看到并操作这三张 Dashboard，负责人于 2026-12-23 确认：先在 PC 企业版中以**模拟数据**实现三张 Dashboard，由部署配置开关控制，可交互、可导出 Excel；数据接入在分类需求恢复后另行提出。界面以已发布的演示页（claude.ai artifact `Q7E9dJ7B5ajxLJX1SBKvtk`）为准。

产品诉求来源：`docs/10-product/PRD-SaiFlow.md` §3.4 场景 1–3、§4.7 运营报表模块。

## What Changes

- PC 企业版新增三张只读 Dashboard：**总览**、**支出**（原型中的"买方 / Buyer"）、**销售**（原型中的"卖方 / Seller"）。术语按负责人 2026-12-23 的决定使用"支出 / 销售 / 其他"（Expense / Sales / Others）。
- 三张 Dashboard 只使用前端生成的**模拟数据**：数据可重现、标有"演示数据"，不读取、不发送任何租户数据，不新增或修改后端接口。
- 三张 Dashboard 由部署配置开关控制；开关关闭时不显示菜单、无法访问页面，现有首页（FR-SYS-171 / 172）与菜单不变。
- 提供期间（预设月份、近 3 个月、年初至今、自定义）与站点筛选；图表、排行、状态分布、AI 洞察与通知可点击并联动筛选交易表；交易表可查看单据详情。
- 支持导出 Excel：整页报表（多个工作表）、交易表（按当前筛选的全部行）与单张单据。
- 界面支持英语 / 泰语 / 中文，沿用 PC 企业版品牌颜色与字体。

## Capabilities

### New Capabilities

- `demo-dashboards`：PC 企业版中基于模拟数据的总览、支出、销售 Dashboard，包括开放范围、各页内容、期间与联动筛选、单据详情与 Excel 导出。新增 FR-SYS-201～FR-SYS-210。

### Modified Capabilities

无。三张 Dashboard 是开关控制的独立页面，不改变 `web-pc` 既有菜单（FR-SYS-094）、首页（FR-SYS-171 / 172）与报表（`reporting`）的行为。见 Decisions 1。

## Non-goals

- 不接入真实数据，不新增后端统计接口，不读取同步库 `saiflow_sync`。
- 不实现"支出 / 销售 / 其他"的自动分类、模板字段角色、按单据号去重，也不在核验中提供手动选择分类（均为已暂缓需求）。
- 不实现真实的 PO 履约状态、3-way matching、应收账龄、产品类别识别或 AI 分析；这些内容在演示中仅为模拟。
- 不替换或修改首页、"单据库"、"报表"菜单；不提供演示中的独立"Documents"页。
- 不涉及 LINE Mini App 与平台管理后台。
- 不提供公司 / 多站点的租户模型；"站点"筛选仅为模拟维度。

## Decisions

负责人于 2026-12-23 确认以下决定：

1. 菜单入口由 `demo-dashboards` 的 FR-SYS-201 定义，作为开关控制的附加入口，不修改 `web-pc` FR-SYS-094 的菜单清单。
2. 开关打开时，所有已注册用户（个人租户与组织）均可见，不受权限点限制；游客不可见。
3. 开关在 TEST 环境打开，Production 环境关闭。
4. "支出 / 销售 / 其他"暂不写入 `Glossary.md`，仅作为演示页面标签；待分类需求恢复时再定义为正式术语。

## Impact

- 影响 `apps/web-pc`：新增三个页面、菜单入口、三语文案与部署配置开关；新增 Excel 生成依赖（需负责人确认，见 plan）。
- 部署：TEST 环境的构建配置打开开关，Production 保持关闭（Decisions 3）。
- 不影响 `services/api`、数据库、LINE Mini App、平台管理后台。
- 后续：分类需求恢复后，以新的 change 将三张 Dashboard 的数据源由模拟数据切换为正式业务数据，届时修改本能力的 FR-SYS-202 与数据相关要求。
