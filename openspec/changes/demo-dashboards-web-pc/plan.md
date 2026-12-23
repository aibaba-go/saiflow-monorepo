# 演示 Dashboard（模拟数据）Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use executing-plans in the main session. Steps use checkbox syntax for tracking.

**Goal:** 在 PC 企业版中按已发布演示页（artifact `Q7E9dJ7B5ajxLJX1SBKvtk`）交付总览、支出、销售三张模拟数据 Dashboard，部署开关控制，可联动筛选并导出 xlsx（FR-SYS-201～210）。

**Architecture:** 纯前端。新增领域目录 `apps/web-pc/src/demo-dashboards/`（与 `billing/`、`reports/` 同级）：确定性的模拟数据生成器与纯函数统计层（可用固定样本单测），zustand 保存跨页共享的期间、站点与每页筛选，SVG 图表组件，xlsx 导出按需加载。三个页面挂在 `RequireUser` 下，路由与菜单只在开关打开时注册；不调用任何 API。

**Tech Stack:** React 18、Ant Design 5、react-router 7、zustand、dayjs、Vitest + React Testing Library、SheetJS `xlsx`。

**Spec:** 本目录 `proposal.md` 与 `specs/demo-dashboards/spec.md`。

## Global Constraints

- 不发出任何读取任务、单据、报表的请求；不新增后端接口；不读取 `saiflow_sync`（FR-SYS-202）。
- 开关关闭时：不注册路由、不生成菜单项，地址落到现有 `NotFound`；首页、单据库、报表不受影响（FR-SYS-201）。
- 颜色只用 `@saiflow/ui` 的 CSS 变量（`brand.css` / `tokens.css`），业务代码与 CSS 中不写十六进制色值（STD-006 §3.7、FR-SYS-132）。
- 文案全部走 i18n 三语字典；日期以 Asia/Bangkok 计算"今日"（沿用 `format.ts` 的曼谷时区约定）。
- 模拟数据以"曼谷今日"为锚点覆盖前 24 个月，固定随机种子；同一日内同条件结果不变。
- 临时产物只放 `temp/`；未经负责人确认不部署 TEST、不推送分支。

## Decisions in this plan（负责人已于 2026-12-23 确认 1–6）

1. **xlsx 来源：** npm 上的 `xlsx` 停在 0.18.5，带已公开漏洞（CVE-2023-30533 原型污染、CVE-2024-22363 ReDoS）；SheetJS 官方从其 CDN 发布修复版。计划以官方 tarball 安装 `xlsx@https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz`，锁定版本，并以动态 `import()` 拆成独立 chunk，只在点击导出时加载。
2. **图表不用 `ChartRenderer`：** `@saiflow/ui` 的 `ChartRenderer` 绑定报表卡片模型、用 canvas 渲染且不暴露点击事件，满足不了 FR-SYS-208 的扇区 / 月份点击与 jsdom 测试。改为本领域内的轻量 SVG 组件（折线、环形、横向条形），颜色取 CSS 变量；不进入 `packages/ui`，以免影响报表。
3. **路由与菜单：** `/dashboard`（总览）、`/dashboard/expense`（支出）、`/dashboard/sales`（销售）；菜单放在"工作区"分组、紧随"首页"之后，名称"总览 / 支出 / 销售"。
4. **"顶部通知"的落点（FR-SYS-208）：** 不写入全局通知铃（那是真实通知，FR-SYS-103）。在 Dashboard 页头放一个"演示提醒"按钮，下拉列出三条模拟提醒；点击后按规格跳转与筛选。
5. **无"单据"页后的跳转：** 总览"最近动态"不提供"查看全部"；"已导出比例"洞察切到业务概览"全部"并高亮"已导出 Excel"图块；业务概览图块点击切到对应 Dashboard 的交易表并按单据类型分页签。
6. **开关：** 构建变量 `VITE_DEMO_DASHBOARDS`，值为 `on` 才开放；`deploy.yml` 按目标固定为 TEST `on`、Production `off`（与 `VITE_LINE_LOGIN` 同一写法，Production 不能继承测试值）。

## Review Focus

- 开关关闭时生产包中路由不可达、菜单无入口（任务 1）。
- 页面在任何情况下不发出 API 请求（任务 2 / 7 的 fetch 断言）。
- 比较期间、净额口径、应收账龄基准日的边界（任务 3）。
- 导出"全部筛选行"而非已显示行；金额为数值格式；贷项通知单为负（任务 8）。
- 三语文案键齐全；泰文 / 中文下布局不溢出（任务 4 / 9）。

### Task 0: 依赖（Decision 1）

**Files:** `apps/web-pc/package.json`、`pnpm-lock.yaml`。

- [x] 负责人确认 Decision 1 后，在 `apps/web-pc` 执行 `pnpm add xlsx@https://cdn.sheetjs.com/xlsx-0.20.3/xlsx-0.20.3.tgz`。
- [x] 运行 `pnpm test`、`pnpm build`，确认安装不影响现有测试与构建。

### Task 1: 开关、路由与菜单（FR-SYS-201）

**Files:** `apps/web-pc/src/config.ts`、`src/App.tsx`、`src/layout/AppLayout.tsx`、`src/layout/icons.tsx`（如需新图标）、`scripts/docker/frontend.Dockerfile`、`.github/workflows/deploy.yml`、`scripts/tests/workflow-config.test.sh`；测试 `src/pages/demo-dashboards.shell.test.tsx`。

**Interfaces:** `config.ts` 导出 `demoDashboardsAllowed(flag: string | undefined): boolean`（仅 `"on"` 为真）与 `demoDashboardsEnabled()`。`AppLayout` 的 `MENU` 在开关打开时插入 `demoOverview` / `demoExpense` / `demoSales` 三项，不在 `GUEST_MENU`，属于 `WORKSPACE`；`selected()` 对 `/dashboard/*` 返回对应键。

- [x] 写测试并确认红灯：开关关闭时菜单无三项、访问 `/dashboard/expense` 渲染 NotFound、首页不变（AC-FR-SYS-201-01）；开关打开时个人租户用户与只有"数据浏览"的成员都看到三项并能打开，游客菜单无三项且地址按游客规则处理（AC-FR-SYS-201-02）。
- [x] 实现开关读取、条件路由（`RequireUser` 内）与菜单项；三项不受权限点过滤。
- [x] Dockerfile 增加 `ARG/ENV VITE_DEMO_DASHBOARDS`；`deploy.yml` 增加 `DEMO_DASHBOARDS: ${{ inputs.environment == 'production' && 'off' || 'on' }}` 与对应 `--build-arg`；`workflow-config.test.sh` 增加三条检查（读取、传入、Production 固定 off）。
- [x] 运行 `pnpm test`、`bash scripts/tests/workflow-config.test.sh`。

### Task 2: 模拟数据（FR-SYS-202）

**Files:** `src/demo-dashboards/mockData.ts`、`src/demo-dashboards/types.ts`、`src/demo-dashboards/dates.ts`、`src/demo-dashboards/mockData.test.ts`。

**Interfaces:** `DemoDoc { id, no, type, cat, party, taxId, prod?, day, amount, site, status, exported, poStatus?, due?, paidDay? }`（`day` 为曼谷日序号）；`generateDemoDocs(today: number): DemoDoc[]`（按日期升序、固定种子、按今日缓存）；`lineItems(doc)` 返回明细与未税 / 增值税合计。生成规则移植自演示页：月度数量与金额目标、季节因子、Zipf 往来方、类型与类别权重、站点、流程 / 履约 / 收款状态。

- [x] 写测试并确认红灯：同一 `today` 两次生成完全相同；覆盖 `today` 之前 24 个月且无未来日期；单据号按类型与月份递增且唯一；每张单据 `lineItems` 明细之和 = 未税合计、未税 + 增值税 = 金额（AC-FR-SYS-209-01 的数据前提）。
- [x] 移植生成器，去掉演示页的固定日期，改为以参数 `today` 为锚点。
- [x] 测试生成耗时（约 4.8 万单据）在 jsdom 中低于 500 ms（实测约 70–190 ms），无需按月懒生成。

### Task 3: 统计与洞察（FR-SYS-203～205、207）

**Files:** `src/demo-dashboards/period.ts`、`src/demo-dashboards/aggregate.ts`、`src/demo-dashboards/insights.ts` 及同名 `*.test.ts`。

**Interfaces:**
- `resolvePeriod(preset | {from,to}, today)` → `{ from, to, prevFrom, prevTo, isMonth }`，自定义日期夹在数据起始日与今日之间并自动对调。
- `catSummary(docs, cat, from, to, site)` → `{ list, amount, byProd, byParty }`（发票减贷项通知单）；`monthlyAmounts`、`docTrend`（≤100 天按周，否则按月对上年同月）、`poStatusCounts`、`arAging(docs, ref, site)`、`payState(doc, ref)`、`topN`。
- `generalInsights` / `expenseInsights` / `salesInsights` 与建议：返回 `{ tone, icon, textKey, vars, target }`，`target` 描述跳转页面、分页签与筛选。

- [x] 写测试并确认红灯（用小型固定样本，而非生成器）：整月 / 当前月 / 年初至今 / 自定义的比较期间与对调（AC-FR-SYS-207-01）；发票 ฿13,500,000、贷项通知单 ฿400,000 得净额 ฿13,100,000，类型占比与排行同口径（AC-FR-SYS-204-01）；开票 2026-09-10、到期 10-10、收款 11-20 的发票在 10 月计入 31–60 天且为逾期、11 月不计入且为已收款（AC-FR-SYS-205-01）；11 月总览数与环比对 10 月全月（AC-FR-SYS-203-01）；"逾期风险"洞察的 N 等于 >60 天未收发票数（AC-FR-SYS-208-02 的数据前提）。
- [x] 实现纯函数；站点过滤在统计入口统一处理。
- [x] 实现说明：账龄筛选（含"逾期 60 天以上"）的交易表取期间结束日仍未收款的全部销售发票，而不限于期间内开具的发票，与账龄图同口径，保证 AC-FR-SYS-208-02 的 N 与表格行数一致（演示页此处取期间内发票，会出现洞察 N 与表格不符）。
- [x] 新增 `reminders(docs, today, start, site)`（Decision 4 的演示提醒），每条带要切换到的期间，使提醒数等于跳转后表格行数。

### Task 4: 三语文案（FR-SYS-202）

**Files:** `src/i18n/demoDashboards.{en,th,zh}.ts`，并展开进 `en.ts` / `th.ts` / `zh.ts`；`src/demo-dashboards/format.ts`（฿ 金额、百万、百分比、按语言的月份与日期）。

- [x] 由演示页的三语字典迁移，键统一前缀 `demo.`；类型 / 类别 / 状态 / 站点名称也作为键。
- [x] 依靠现有 `i18n.test.ts` 的三语键一致检查；补 `format.test.ts`（泰语月份缩写、中文日期、负数与百万格式）。
- [x] 另增 `src/demo-dashboards/labels.ts`（类型 / 分类 / 状态 / 站点等代码的名称查找）及测试，确保每个代码都有三语文案。

### Task 5: 共享状态（FR-SYS-207、208）

**Files:** `src/demo-dashboards/store.ts`、`store.test.ts`。

**Interfaces:** zustand `useDemoDashboard`：`period`、`site`、`expense/sales: { tab, filters: { party?, prod?, po?, aging? }, limit }`、`general: { overviewTab, topTab }`；动作 `setPeriod`、`setSite`、`toggleFilter`、`removeFilter`、`clearFilters`、`setTab`、`showMore`、`applyTarget(target)`。建议标记独立存 `localStorage`（键 `saiflow.demoDashboards.recs`，读写包 try/catch）。

- [x] 测试：切期间 / 站点重置 `limit`；状态与账龄筛选切分页签；`applyTarget` 覆盖原筛选；建议标记刷新后保留（AC-FR-SYS-206-02）。
- [x] 实现 store；不持久化期间与筛选（刷新回到默认当前月的上一个整月，与演示一致）。
- [x] 实现说明：字段名为 `preset`（`null` 表示默认的上一个整月）、`overview`（含 `highlight`）；另含 `exportedIds` 与 `markExported`，供任务 8 记录本次访问中已导出的单据。

### Task 6: 组件（FR-SYS-206、208、209）

**Files:** `src/demo-dashboards/components/{LineChart,DonutChart,BarRanking,KpiCard,InsightList,RecommendationList,FilterChips,StatusTag,TransactionTable,DocumentDrawer,PeriodSiteBar,DemoReminders}/index.tsx` 及同目录 `*.test.tsx`；样式 `src/demo-dashboards/demoDashboards.css`。

- [x] 写测试并确认红灯：环形图扇区与图例点击回调同一键、再次点击取消；折线图悬停显示本期与比较值、点击有数据的月份回调、未来月份无点；交易表 70 张采购订单先显示 8 张、"显示更多"后 18 张并显示 18 与 70，状态列为履约状态，贷项通知单为负数（AC-FR-SYS-206-01）；详情面板三项合计一致、无可编辑控件、Esc / 关闭 / 遮罩可关闭（AC-FR-SYS-209-01）；筛选标签逐个移除与"清除筛选"。
- [x] 实现组件：SVG 图表（`role="img"` + `aria-label`，扇区与图例为按钮可键盘操作）；交易表用 antd `Table`；详情用 antd `Drawer`；期间选择用 antd `Dropdown` + `DatePicker.RangePicker`，站点用 `Select`。
- [x] 样式只用 CSS 变量；PC 宽度规则遵循 FR-SYS-135，窄屏单列。
- [x] 实现说明：本任务的组件先于测试写成，未单独跑红灯；测试补齐后覆盖上述行为。期间选择用 antd `Select`（预设 + "自定义"）+ `RangePicker` + "应用"，站点用 `Select`；详情面板的 Esc 关闭在 jsdom 中直接向对话框发送按键。颜色经 `components/tones.ts` 映射到 CSS 变量，样式文件中无字面色值、所用变量均已定义（已脚本检查）。

### Task 7: 三个页面（FR-SYS-203～205、208）

**Files:** `src/pages/DemoDashboardPages.tsx`（三个页面入口）；`src/demo-dashboards/{OverviewDashboard,CategoryDashboard,DemoFrame}.tsx`、`useDemoData.ts`、`useGoTo.ts`、`text.ts`；测试 `src/pages/demo-dashboards.test.tsx`。

- [x] 写测试并确认红灯：标题旁"演示数据"标记与底部说明；刷新与切换语言后数字不变（AC-FR-SYS-202-02）；切换租户数字不变且 `fetch` 未被调用于任务 / 单据 / 报表（AC-FR-SYS-202-01）；总览业务概览切"支出"显示四类图块、排行切"主要供应商"、最近动态状态只为三种（AC-FR-SYS-203-02）；点"原材料"再点供应商第 1 名再移除标签的交易表结果（AC-FR-SYS-208-01）；总览点逾期风险洞察跳到销售"发票"且行数等于 N（AC-FR-SYS-208-02）；点趋势 9 月后三页都为 9 月（AC-FR-SYS-208-03）；选站点后切到总览沿用（AC-FR-SYS-207-02）；销售"发票"分页签只列销售发票且状态为收款状态（AC-FR-SYS-204-02）。
- [x] 按演示页布局实现；页头含期间 / 站点、"导出报表"、"演示提醒"（Decision 4）；使用现有 `Page` 组件。
- [x] 实现说明：页面测试以 `vi.useFakeTimers({ toFake: ["Date"] })` 固定"今日"为 2026-12-23。三个页面改为懒加载（独立 chunk 约 44 KB），开关关闭的构建不加载其代码；主包仅增加三语文案等约 25 KB。导出按钮与行下载在任务 8 接入。

### Task 8: 导出 xlsx（FR-SYS-210）

**Files:** `src/demo-dashboards/exportXlsx.ts`、`exportXlsx.test.ts`。

**Interfaces:** `exportTable(rows, ctx)`、`exportReport(page, ctx)`、`exportDocument(doc, ctx)`；内部 `await import("xlsx")` 生成工作簿，`Blob` + 临时链接下载；文件名 `saiflow-{overview|expense|sales}[-report]-{from}_{to}.xlsx`、单据为 `{单据号}.xlsx`。成功后将导出的已完成单据标为已导出（store 内覆盖表，不改生成器缓存）。

- [ ] 写测试并确认红灯（用 `XLSX.read` 回读生成的数据，不触发真实下载）：筛选 46 行只显示 8 行时导出含表头 + 46 行、金额为数值且格式 `#,##0.00`、文件名含页面与期间（AC-FR-SYS-210-01）；支出报表 6 个工作表、总览报表 5 个工作表（AC-FR-SYS-210-02）；单据文件三项合计与详情一致（AC-FR-SYS-210-03）；生成失败时提示失败且页面数据不变。
- [ ] 实现；表头与名称按当前语言。

### Task 9: 收尾验证

**Files:** `openspec/changes/demo-dashboards-web-pc/verification.md`。

- [ ] 在 `apps/web-pc` 运行 `pnpm test`、`pnpm lint`、`pnpm build`；确认构建产物中 xlsx 为独立 chunk。
- [ ] 本地 `pnpm dev`（`VITE_DEMO_DASHBOARDS=on` 与未设置各一次）逐条走查 AC-FR-SYS-201～210，英 / 泰 / 中各看一遍，记录到 `verification.md`。
- [ ] 与演示页对照截图，差异记录在 `verification.md`。
- [ ] 负责人确认后再合并与部署 TEST；Production 保持关闭。

## Checkpoints（需负责人确认）

1. 开工前：Decisions 1–6。
2. 任务 1 完成后：菜单位置与名称、开关行为。
3. 任务 7 完成后：三页本地走查（可给截图）。
4. 任务 9 完成后：`verification.md` 与是否部署 TEST。
