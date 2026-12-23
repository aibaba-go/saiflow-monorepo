import { describe, expect, it } from "vitest";

import { isMessageKey, translate } from "../i18n";
import { LANGS } from "../stores/language";
import {
  AGING_FILTERS, DEMO_CATS, DEMO_PRODS, DEMO_STATUSES, DEMO_TYPES, PAY_STATES, PO_STATUSES, SITE_FILTERS,
  agingName, catName, payName, poName, prodName, siteName, statusName, typeName,
} from "./labels";

describe("demo code names (FR-SYS-202)", () => {
  it("every code has a text key", () => {
    const keys = [
      ...DEMO_TYPES.map((v) => `demo.type.${v}`), ...DEMO_CATS.map((v) => `demo.cat.${v}`),
      ...DEMO_PRODS.map((v) => `demo.prod.${v}`), ...DEMO_STATUSES.map((v) => `demo.wf.${v}`),
      ...PO_STATUSES.map((v) => `demo.poState.${v}`), ...PAY_STATES.map((v) => `demo.pay.${v}`),
      ...AGING_FILTERS.map((v) => `demo.aging.${v}`), ...SITE_FILTERS.map((v) => `demo.site.${v}`),
    ];
    for (const k of keys) expect(isMessageKey(k), k).toBe(true);
  });

  it("names follow the language", () => {
    for (const lang of LANGS) {
      const t = (k: Parameters<typeof translate>[1], v?: Parameters<typeof translate>[2]) => translate(lang, k, v);
      for (const v of [typeName(t, "INV"), catName(t, "EXP"), prodName(t, "RAW"), statusName(t, "REVIEW"),
        poName(t, "PARTIAL"), payName(t, "LATE"), agingName(t, "GT60"), siteName(t, "HQ")]) {
        expect(v).not.toMatch(/^demo\./);
      }
    }
    const zh = (k: Parameters<typeof translate>[1]) => translate("zh", k);
    expect(catName(zh, "EXP")).toBe("支出");
    expect(poName(zh, "PARTIAL")).toBe("部分交付");
  });
});
