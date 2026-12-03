# Web 套餐到期提示

## Why

TEST 中，同时有已到期套餐和免费额度的组织，在套餐用量卡看到两个日期，难以分辨哪个是套餐到期日。对应 [PRD §4.9 账户、租户与计费模块](../../../docs/10-product/PRD-SaiFlow.md#49-账户租户与计费模块) 的用量与到期信息、P0 FR-SYS-102。

## What Changes

- Web 套餐页参照移动端的到期提醒样式，明确显示已到期的档位及唯一的套餐到期日。
- 保留免费额度剩余次数及已有的暂停状态；仅在套餐已到期的用量卡不再显示免费额度到期日。

## Capabilities

### Modified Capabilities

- `web-pc`：细化 FR-SYS-102 的套餐到期展示及验收场景。

## Impact

仅影响 Web 套餐页的用量卡及 en、th、zh 显示。另一个在途变更 `owner-review-ui-fixes` 也修改 FR-SYS-102；合并规格时保留其套餐目录卡片布局和 AC-FR-SYS-102-04，本变更从 AC-FR-SYS-102-05 起编号。

## Non-goals

不改首页、LINE Mini、套餐目录卡片、费用与申请、免费额度有效期、余额、识别或确认资格。
