import { describe, expect, it } from "vitest";

import { runs, scale } from "./components/TrendChart";
import { dayOf } from "./dates";
import { formatAxis, formatBaht, formatChange, formatDate } from "./format";
import { defaultPreset, presetsFor, resolvePeriod } from "./period";

const today = dayOf(2026, 12, 30);

describe("periods (FR-REPORT-037)", () => {
  it("opens on the last whole month and says what is meant", () => {
    expect(resolvePeriod(defaultPreset(today), today)).toEqual({ from: "2026-11-01", to: "2026-11-30", compare: "month" });
    expect(presetsFor(today).map((p) => resolvePeriod(p, today)).map((p) => [p.from, p.to, p.compare])).toEqual([
      ["2026-12-01", "2026-12-30", "mtd"],
      ["2026-11-01", "2026-11-30", "month"],
      ["2026-10-01", "2026-10-31", "month"],
      ["2026-09-01", "2026-09-30", "month"],
      ["2026-10-01", "2026-12-30", "custom"],
      ["2026-01-01", "2026-12-30", "ytd"],
    ]);
  });
  it("crosses the new year and treats a finished month as whole", () => {
    expect(resolvePeriod(defaultPreset(dayOf(2027, 1, 5)), dayOf(2027, 1, 5))).toEqual({ from: "2026-12-01", to: "2026-12-31", compare: "month" });
    expect(resolvePeriod({ kind: "month", year: 2026, month: 12 }, dayOf(2026, 12, 31)).compare).toBe("month");
  });
});

describe("formats", () => {
  it("groups amounts without changing a digit", () => {
    expect(formatBaht("1916300.72")).toBe("฿1,916,300.72");
    expect(formatBaht("-30000.00")).toBe("−฿30,000.00");
    expect(formatBaht("999999999999.99")).toBe("฿999,999,999,999.99");
    expect(formatBaht("0.00")).toBe("฿0.00");
  });
  it("signs changes, shortens axis ticks and writes dates per language", () => {
    expect(["10.0", "-3.5", "0.0"].map(formatChange)).toEqual(["+10.0%", "−3.5%", "0.0%"]);
    expect([0, 250000, -1500000, 500].map(formatAxis)).toEqual(["0", "250K", "−1.5M", "500"]);
    expect((["en", "th", "zh"] as const).map((l) => formatDate("2026-08-04", l))).toEqual(["Aug 4, 2026", "4 ส.ค. 2026", "2026年8月4日"]);
  });
});

describe("trend chart", () => {
  it("contains zero and every value", () => {
    for (const values of [[100000, -30000], [5], [-5, -80], [], [0], [1902125.22]]) {
      const { min, max, ticks } = scale(values);
      expect(min).toBeLessThanOrEqual(Math.min(0, ...values));
      expect(max).toBeGreaterThanOrEqual(Math.max(0, ...values));
      expect(max).toBeGreaterThan(min);
      expect(ticks.some((v) => v === 0)).toBe(true);
      expect(ticks.length).toBeLessThanOrEqual(7);
    }
  });
  it("breaks the line at months without documents", () => {
    expect(runs([1, 2, null, 0, null, null, 7])).toEqual([[0, 1], [3], [6]]);
    expect(runs([null, null])).toEqual([]);
  });
});
