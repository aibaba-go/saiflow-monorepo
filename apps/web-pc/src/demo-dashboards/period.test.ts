import { describe, expect, it } from "vitest";

import { dayOf } from "./dates";
import { defaultPreset, presetsFor, resolvePeriod } from "./period";

const TODAY = dayOf(2026, 12, 23);
const START = dayOf(2024, 12, 1);
const resolve = (p: Parameters<typeof resolvePeriod>[0]) => resolvePeriod(p, TODAY, START);

describe("periods and comparison periods (FR-SYS-207)", () => {
  it("a whole month compares with the whole previous month (AC-FR-SYS-203-01)", () => {
    expect(resolve({ kind: "month", year: 2026, month: 11 })).toEqual({
      from: dayOf(2026, 11, 1), to: dayOf(2026, 11, 30),
      prevFrom: dayOf(2026, 10, 1), prevTo: dayOf(2026, 10, 31), isMonth: true,
    });
    const jan = resolve({ kind: "month", year: 2026, month: 1 });
    expect([jan.prevFrom, jan.prevTo]).toEqual([dayOf(2025, 12, 1), dayOf(2025, 12, 31)]);
    const mar = resolve({ kind: "month", year: 2026, month: 3 });
    expect([mar.prevFrom, mar.prevTo]).toEqual([dayOf(2026, 2, 1), dayOf(2026, 2, 28)]);
  });

  it("the current month runs to today and compares with as many days of last month", () => {
    expect(resolve({ kind: "month", year: 2026, month: 12 })).toEqual({
      from: dayOf(2026, 12, 1), to: TODAY,
      prevFrom: dayOf(2026, 11, 1), prevTo: dayOf(2026, 11, 23), isMonth: true,
    });
  });

  it("year to date compares with the same span last year", () => {
    expect(resolve({ kind: "ytd" })).toEqual({
      from: dayOf(2026, 1, 1), to: TODAY,
      prevFrom: dayOf(2025, 1, 1), prevTo: dayOf(2025, 12, 23), isMonth: false,
    });
  });

  it("the last 3 months start on the first of the month two months back", () => {
    const p = resolve({ kind: "last3" });
    expect([p.from, p.to]).toEqual([dayOf(2026, 10, 1), TODAY]);
    expect([p.prevFrom, p.prevTo]).toEqual([p.from - (p.to - p.from + 1), p.from - 1]);
  });

  it("a custom range swaps reversed dates and compares with the span just before (AC-FR-SYS-207-01)", () => {
    expect(resolve({ kind: "custom", from: dayOf(2026, 11, 20), to: dayOf(2026, 11, 11) })).toEqual({
      from: dayOf(2026, 11, 11), to: dayOf(2026, 11, 20),
      prevFrom: dayOf(2026, 11, 1), prevTo: dayOf(2026, 11, 10), isMonth: false,
    });
  });

  it("a custom range is kept between the data start and today", () => {
    const p = resolve({ kind: "custom", from: dayOf(2020, 1, 1), to: dayOf(2030, 1, 1) });
    expect([p.from, p.to]).toEqual([START, TODAY]);
  });

  it("offers the current month, three whole months before it, last 3 months and year to date", () => {
    expect(presetsFor(TODAY)).toEqual([
      { kind: "month", year: 2026, month: 12 },
      { kind: "month", year: 2026, month: 11 },
      { kind: "month", year: 2026, month: 10 },
      { kind: "month", year: 2026, month: 9 },
      { kind: "last3" },
      { kind: "ytd" },
    ]);
    expect(presetsFor(dayOf(2027, 1, 5)).slice(0, 2)).toEqual([
      { kind: "month", year: 2027, month: 1 },
      { kind: "month", year: 2026, month: 12 },
    ]);
  });

  it("opens on the last whole month", () => {
    expect(defaultPreset(TODAY)).toEqual({ kind: "month", year: 2026, month: 11 });
    expect(defaultPreset(dayOf(2027, 1, 5))).toEqual({ kind: "month", year: 2026, month: 12 });
  });
});
