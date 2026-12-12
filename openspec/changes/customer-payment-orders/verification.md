# 客户支付订单验证记录

日期：2026-12-12。范围：FR-SYS-176/180/194–200、184/185/053/187。用户已确认图片设计并要求开始实施；未提交、推送、部署、归档或操作真实付款。

## 交付与状态

- PC：独立 `/orders`、菜单待支付角标、五筛选、原单续付、取消二次确认、确认中显式刷新、套餐顶部提醒及同周期防重复购买、结果页订单入口。
- LINE Mini：`#/orders`、我的账户与服务入口和数量、待支付优先卡片、五筛选、LIFF 外部续付、二次确认、套餐提醒和结果入口；不增加底栏。
- 后端：三个客户操作 API、同租户/套餐/周期并发防重复、24 小时资格、全关联 Stripe 会话核对、首次客户取消身份与来源、失败证据和迟到付款保留；列表与结果仍只读。
- 后台：显示客户取消与客户身份，管理员原有操作不变。迁移 `0034`、OpenAPI、typed client、术语与数据模型已更新。
- 最终全量后端 2524 项、前端 workspace 1334 项通过，完整 lint/build/test exit 0；规格、Ruff、空白和文件一致性检查通过。下面的真实付款、可见截图与独立审查边界仍未完成。

## 自动化证据

工作目录为 `temp/customer-payment-orders-worktree/`。Python 命令在其 `services/api/` 执行，使用原工作区已有虚拟环境；前端使用 `npm exec --yes --package=pnpm@12.11.2 -- pnpm`。

| 检查 | 命令/结果 | 证据 |
|---|---|---|
| 规格 | `openspec validate customer-payment-orders --strict`，有效 | 本次终端输出 |
| 后端支付 focused | 客户订单、原支付创建、取消、webhook，92 passed | 已读取本次运行输出 |
| 迁移及支付回归 | `pytest -q tests/integration/test_integration_consumption_schema.py tests/integration/test_migrations.py tests/integration/test_notifications_schema.py tests/integration/test_ocr_schema.py tests/integration/test_customer_payment_orders.py tests/integration/test_payment_orders.py tests/integration/test_payment_cancellation.py tests/integration/test_payment_webhooks.py`，123 passed，110.55s | `temp/backend-migrations-green.log` |
| 后端静态检查 | 对本次模型、仓库、路由、schema、service、迁移和测试执行 `python -m ruff check`，All checks passed | 本次终端输出 |
| 前端完整验证 | `pnpm -r lint && pnpm -r build && pnpm -r test --maxWorkers=2`，exit 0；api-client 5、ui 210、LINE 465、PC 379、admin 267 passed | `temp/lint-complete.log`、`build-complete.log`、`workspace-complete.log` |
| 身份/租户补充 | PC 8 passed；LINE 7 passed | `temp/pc-scope-final.log`、`line-scope-final.log` |
| 订单错误态修正 | PC 订单页 11 passed，包括实际点击重载后重新请求 | `temp/pc-orders-retry-green.log` |
| 最后完整前端验证 | `pnpm -r lint && pnpm -r build && pnpm -r test --maxWorkers=2`，exit 0；api-client 5、ui 210、LINE 470、PC 382、admin 267，共 1334 passed | `temp/lint-final-delivery.log`、`build-final-delivery.log`、`workspace-final-delivery.log` |
| 后端完整验证 | `pytest -q --tb=short --show-capture=no`，2524 passed，1494.98s，exit 0 | `temp/backend-full-final.log` |
| 空白检查 | `git diff --check`，通过 | 本次终端输出 |

专用数据库为 `saiflow_test_customer_orders_verified`，`127.0.0.1:55447`，设置 `REQUIRE_INTEGRATION=1`，并以 `NO_PROXY=localhost,127.0.0.1` 避免本机代理影响 HTTPX。没有使用生产或 TEST 环境数据库。全量 pytest 期间不并发执行其他数据库测试。

### RED → GREEN 与修正

- 原单、取消来源、权限和 UI 新入口先有失败测试，再实现；不改变支付快照、原期限、订阅和用量。
- 提醒区与订单行/卡片可重复提交同一订单：新增测试先失败，使用按用户/租户/订单共享的 React Query mutation 状态后通过。
- LINE 待支付未置顶、确认中缺少禁止重复付款提示、订单页缺少顶部提醒，均观察到失败后修正。
- 陈旧服务端 pending 在原期限后仍显示待支付：两端回归先失败，加入只读过期派生。最终 lint 发现渲染直接读取 `Date.now()` 不纯，改用初始化状态与到期定时器，不屏蔽 lint 规则。
- 共享 mutation 的不同 API 返回类型、派生查询 data 的可空类型、测试数组索引与 fixture 身份可空类型，由完整 build 揭示并修正；未用类型检查豁免。
- 首次全量后端运行没有通过：旧迁移测试仍断言 head `0033`，且 Stripe 表 roundtrip 重建后未恢复 `0034` 列，导致后续查询失败。停止该次运行，在新专用数据库复现 3 failed/1 passed，更新 head 并恢复 `0034` upgrade/downgrade 后，相关 123 项通过；另启最终全量运行。
- 首次前端 workspace 运行有旧菜单断言失败，以及后台 `sync/wizard.test.tsx` 的 header+lines preset 用例 15 秒超时。更新菜单预期并限制 worker 后，完整后台 267 项及完整 workspace 通过。保留原失败记录，不声称首次运行成功。
- 最后追加错误态用例的两次完整运行：LINE 470、后台 267 通过；PC 均为 381 passed/1 failed，lint/build 均通过。同步查找改为异步等待仍失败；独立用例重现后读取完整 DOM，确认按钮已结束请求，但 jsdom 没有结束 Ant Design 退场动画，零宽度图标保留 aria-label loading，精确名称不会恢复。测试改为等实际查询完成、按文案后缀找按钮，并点击验证新增一次 GET；未改生产逻辑，PC 订单页 11 项通过，另启最终完整验证。保留 `workspace-release-check.log` 与 `workspace-handoff.log` 的失败记录。
- lint 仍有三个既有报表页 hook dependency warning；没有错误。测试还有既有 jsdom pseudo-element 和 Ant Design/act warning，未扩展修改无关页面。

## 验收映射

| 需求 / AC 范围 | 主要证据 |
|---|---|
| 176-05/06/07；180-04；197 | `test_duplicate_pending_and_concurrent_creation`、`test_expiry_prevents_actions_but_allows_new_order`、`test_resume_original_order_and_cancel_source` |
| 194-01/02/03/04/07 | 原单与终态参数化、隐藏绑定 paid/processing 会话、配置替换仍使用原链接及快照变化拒绝测试 |
| 195-01/03/05/06/08；197-02 | 客户取消不改变 snapshot、管理员幂等重试、部分关闭失败及迟到付款证据；原取消套件多会话、安全状态与并发回归 |
| 196-01/02/04 | 三操作授权先于 Stripe、CSRF、显式核对仅开通一次、被动列表不核对；原支付与 webhook 只读/隔离回归 |
| 198 / 200 | PC `orders.test.tsx`：发现、原单续付、确认取消、共享请求锁、期限、筛选、租户迟到响应、无权限；套餐原订单确认回归 |
| 199 / 200 | LINE `orders.test.tsx`：LIFF 外部窗口、不重复建单、共享锁、待支付优先、期限、取消确认、租户切换不打开旧 URL、权限变化关闭确认 |
| 184/185/053 | 两端原 billing/payment 套件与浏览器套餐/取消结果页检查 |
| 187 / 197 | 后台客户取消与迟到状态展示测试、原管理员套件；浏览器显示“已取消（客户取消）”与“取消客户: 7” |

该表是主要证据导航，不表示逐条 AC 都完成真实环境人工验收。

## 浏览器检查

仅使用内存 fixture API `127.0.0.1:8013`，PC `5196`、LINE `5193`、后台 `5197`；三个开发服务器代理均明确指向 fixture。后台默认代理忽略环境变量的旧端口没有用于写入。

- PC：从组织切到个人账户找到 #71/#72、菜单数字、取消二次确认及确认前没有 POST；成功后保留已取消行和客户来源；paid 场景续付返回最新 Activated，不跳转、不建单；闭合筛选仅保留 #72；空态正确；503 显示可重试错误而非空历史。
- LINE：正确 HashRouter 订单页显示卡片和提醒；确认取消更新客户来源并移除提醒；“Cancelled / expired” 筛选保留已取消 #71 与过期 #72；我的入口非零显示 `1 pending payment(s)`、零不显示数量，底栏仍 Home/History/My；套餐页没有完整历史，选择 Kinder/Yearly 显示原订单 #71，fixture 确认没有新增 POST。最终正常订单路径控制台无 error/warn，五个 fetch 均为 200。
- 两端取消付款结果均停止等待，提供 View orders / Go to Plans / Home，不自动支付或开通。
- 后台显示“已取消（客户取消）”及取消客户 ID（fixture 中为 7）；原管理员重新核对/取消按钮仍保留。
- 使用同源真实应用 iframe 检查 LINE 320/390px：en/zh/th 的标题、金额、测试标记、筛选和操作完整；文档宽度不超过 viewport；泰语取消确认在 320px 时 left/right 为 16/304，390px 为 25/365，没有越界。
- 控制台：正常订单路径检查无应用异常；故障场景的 503 是预期 fixture 网络错误。最初误用非 hash LINE 路径进入 OCR 首页引发不适配 fixture 的错误，改正确路由后验证，未当作订单生产缺陷。

### 尚未覆盖的人工边界

- 内置浏览器窗口隐藏，原生截图返回 `NATIVE_BROWSER_VIEWPORT_UNAVAILABLE`；没有实现后截图。iframe 测量不能替代可见手机视觉、长内容与键盘/遮挡的人工验收。
- LINE 503 场景因隐藏窗口暂停重试而停留在加载；网络 503 已确认，错误/空态区分以组件测试补充，不声称完成该场景可见浏览器验收。
- 未进行真实 Stripe Payment Link、真实付款、关闭真实 Checkout Session、真实 webhook 或真实 LINE 内客户端测试。LIFF 外部窗口使用自动化 fake；后端使用 fake Stripe。
- 没有在共享环境执行迁移或上线，需要另行授权发布与真实付款验收。

## 最终审查与裁定

- Final review: self-review。独立 `general-purpose` 审查代理被配置拒绝，未更换代理类型规避；作者自审弱于独立审查，不能宣称已获独立批准。
- 自审检查权限/CSRF 顺序、租户缓存与迟到响应、原引用与期限、全部会话、锁顺序、首次取消来源、取消不改变用量、迁移 evidence-loss 防护、后台既有能力和生成契约。
- Ruling: LINE 三语言落在现有 `i18n/en.ts`、`th.ts`、`zh.ts`，不是 plan 速记的 `payments.*.ts`；沿用项目结构，避免新增资源加载路径。
- Ruling: API 契约更新生成的 OpenAPI 与 typed client，稳定导航文档 API-Spec 不手写重复接口定义；代价是阅读导航时须打开生成契约。
- Minor deferred: 客户历史中的 reason 技术码作为翻译后的原因标签附加显示，未逐码另造展示文案；LINE 旧 PaymentHistory export 未清理，PaymentDetails 仍在使用。均不扩展本次实现范围。
- OpenSpec strict validation 有归档提示：payments main spec 尚不存在，web-pc/admin 的旧支付 requirement 尚未进入 main specs。依赖 `stripe-one-time-payment` 的归档顺序，本次不归档该依赖或本 change。

## 工作区保护

基线 HEAD `567d765a0d548680bba4d0baaaa1694f6a67ef44`。按文件白名单确认 feature worktree 与主工作区无重叠修改，将原文件备份至 `temp/customer-payment-orders-transfer-backup/` 后同步 58 个文件；逐文件 SHA-256 一致，11 个用户既有文件哈希未变。之后的错误态测试修正与验证记录同样保持两份一致；不复制 node_modules、构建产物或其他 change。保留用户既有部署脚本、验证记录、Data-Sync-Guide 与 User-Manual；本地实施与同步阶段未执行 merge、stash、commit 或 push。原工作区 strict validation 与 `git diff --check` 已通过。

## 提交与 TEST 发布

- 用户随后明确要求“提交并部署”，授权本次功能选择性提交和按既有 develop → CI → TEST 流程发布；不部署 production，不进行真实付款或修改 Stripe 配置。
- 发布前远端 develop 与本地基线一致；TEST 三个站点的健康检查均为 `status=ok`、`database=ok`、版本 `567d765a0d548680bba4d0baaaa1694f6a67ef44`，该版本 CI 成功。
- 提交前再次执行完整后端 `ruff check .`、`ruff format --check .`：检查通过，487 个文件格式正确。本次代码与刚完成 2524 项后端、1334 项前端验证的内容一致。
- 仅提交本次 58 个功能与契约/验证文件；用户既有 11 个文件不暂存、不提交。CI 与实际部署结果待完成后补录。
