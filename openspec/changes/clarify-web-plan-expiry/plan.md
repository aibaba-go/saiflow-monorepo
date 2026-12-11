# Web 套餐到期提示 Implementation Plan

> **For agentic workers:** Use `executing-plans` and `test-driven-development` in the main session.

**Goal:** Web 套餐页在已到期时只显示套餐到期日，且不隐藏免费额度余量或暂停信息。

**Architecture:** `PlansPage` 显式启用共用 `UsageCard` 的到期提醒；只有 `plan !== null && !active` 才替换日期行。复用现有用量和曼谷日期格式，不新增接口或改账务判断。

**Tech Stack:** React、Ant Design、TypeScript、Vitest / React Testing Library。

**Spec:** [FR-SYS-102 / AC-FR-SYS-102-05–07](specs/web-pc/spec.md)。套餐目录与另一在途变更的 AC-04 保持原状；后续归档时合并两份 delta，不以本变更覆盖目录条款。

## Global Constraints

- 仅 Web 套餐页已到期卡采用新展示；有效套餐、从未开通套餐、首页和 LINE Mini 保持原样。不改申请、价格、额度和识别/确认资格。
- 醒目提示不只靠颜色，en/th/zh 齐全；日期用曼谷时区；保留免费额度余量及暂停文案。

## Review Focus

- 到期和免费额度两种日期不可混同：本地日期跨 UTC 日、日期只出现一次，首页原样（任务 1）。
- 有效套餐和从未开通套餐均不出现到期提醒；组织余量为零和个人额度暂停仍按原规则显示余量（任务 1）。
- en/th/zh 均显示档位与日期，不暗示组织免费额度失效（任务 1）。

---

### Task 1: 套餐页到期提醒（FR-SYS-102）

**Files:** `apps/web-pc/src/pages/billing.test.tsx`、`apps/web-pc/src/pages/PlansPage.tsx`、`apps/web-pc/src/billing/UsageCard.tsx`、`apps/web-pc/src/i18n/{en,th,zh}.ts`。

**Interfaces:** `UsageCardProps.showPlanExpiryAlert?: boolean` 默认为 `false`；仅 `PlansPage` 传入。新增本地化键 `usage.planExpiredNotice`，参数 `{ plan, date }`。

- [x] **RED：** 在 `billing.test.tsx` 加 `shows a single Bangkok expiry on plans only`（AC-05，组织 Starter 的 UTC 时间跨到曼谷 11/30；卡内提醒含 Starter 且只出现一次 `2026-11-30`，仍有 77 次，无 `2026-12-13`；同用量的首页仍显示免费额度日期）；`keeps dates for active and never-subscribed plans`（AC-06，无提醒、原日期仍在）；`keeps paused personal free scans on expired plans`（AC-07，Kinder、余额、暂停均在）；en/th/zh 参数化断言提醒包含相应文字、档位和日期。
- [x] 执行 `pnpm --filter @saiflow/web-pc test src/pages/billing.test.tsx`；到期提示和重复日期断言应因功能尚未实现而失败，非到期控制组仍通过。
- [x] **GREEN：** `UsageCard` 在 opt-in 且已到期时用带图标、可访问文字的 Ant Design warning Alert 呈现档位和 `formatBangkokDate(plan.ends_at)`；隐藏免费额度到期日与旧套餐日期行，不改变其他分支。为 en/th/zh 填充键；不改 `HomePage`、LINE Mini 或套餐目录。
- [x] 重跑目标用例、Web PC 全套 `test` / `lint` / `build`；启动 Vite，用浏览器跑已到期、有效、从未开通及首页对照，用 en/th/zh 检查日期、余量、暂停和窄屏。把实际证据记入 `verification.md`。
- [x] 独立审查（如可用），只提交本 change 的规格、方案、实现和证据，不包含其他工作区改动。

## 负责人确认与交付

确认点：仅在 Web 套餐页给共用用量卡启用到期提醒，不改账务 API 或套餐目录。随后按 TDD 实现；与单据库删除分别提交，经 GitHub Actions 验证同一个最终提交后部署 TEST，核对健康和版本，交负责人验收；不归档、不合并默认分支、不部署生产。
