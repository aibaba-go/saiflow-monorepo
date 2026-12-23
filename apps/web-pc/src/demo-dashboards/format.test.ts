import { describe, expect, it } from "vitest";

import { dayOf } from "./dates";
import { delta, formatAmount, formatBaht, formatDay, formatMillions, formatMonth, formatPct, monthShort } from "./format";

describe("demo number formats (FR-SYS-202)", () => {
  it("baht for KPIs, two decimals for tables, a true minus for negatives", () => {
    expect(formatBaht(12_480_000)).toBe("฿12,480,000");
    expect(formatBaht(1234.56)).toBe("฿1,235");
    expect(formatAmount(580000)).toBe("580,000.00");
    expect(formatAmount(-4500.5)).toBe("−4,500.50");
  });

  it("millions from one million on, in the language's word", () => {
    expect(formatMillions(12_480_000, "en")).toBe("฿12.48M");
    expect(formatMillions(12_480_000, "zh")).toBe("฿12.48M");
    expect(formatMillions(12_480_000, "th")).toBe("฿12.48 ล้าน");
    expect(formatMillions(420_000, "en")).toBe("฿420,000");
  });

  it("whole percents from 10%, one decimal below", () => {
    expect(formatPct(0.256)).toBe("26%");
    expect(formatPct(0.085)).toBe("8.5%");
    expect(formatPct(0)).toBe("0.0%");
    expect(formatPct(Number.NaN)).toBe("–");
  });

  it("a change against the comparison: direction and signed percent", () => {
    expect(delta(112, 100)).toEqual({ dir: "up", text: "+12%" });
    expect(delta(95, 100)).toEqual({ dir: "down", text: "−5.0%" });
    expect(delta(100, 100)).toEqual({ dir: "flat", text: "0.0%" });
    expect(delta(5, 0)).toBeNull();
  });

  it("dates and months per language", () => {
    const d = dayOf(2026, 11, 30);
    expect(formatDay(d, "en")).toBe("Nov 30, 2026");
    expect(formatDay(d, "th")).toBe("30 พ.ย. 2026");
    expect(formatDay(d, "zh")).toBe("2026年11月30日");
    expect(monthShort(11, "th")).toBe("พ.ย.");
    expect(monthShort(11, "zh")).toBe("11月");
    expect(formatMonth(2026, 9, "en")).toBe("Sep 2026");
    expect(formatMonth(2026, 9, "th")).toBe("ก.ย. 2026");
    expect(formatMonth(2026, 9, "zh")).toBe("2026年9月");
  });
});
