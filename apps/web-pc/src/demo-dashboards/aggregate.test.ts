import { describe, expect, it } from "vitest";

import {
  agingOf, arAging, catSummary, docTrend, inRange, monthlyAmounts, outstanding, payState,
  poStatusCounts, topN, transactionRows,
} from "./aggregate";
import { dayOf } from "./dates";
import { generateDemoDocs } from "./mockData";
import { resolvePeriod } from "./period";
import type { DemoDoc } from "./types";

let nextId = 1;
function doc(over: Partial<DemoDoc>): DemoDoc {
  const id = nextId++;
  return {
    id, no: `X-${id}`, type: "INV", cat: "EXP", party: "A Co., Ltd.", taxId: "0100000000001",
    prod: "RAW", day: dayOf(2026, 11, 10), amount: 100, site: "HQ", status: "COMPLETED", exported: false,
    ...over,
  };
}
const sorted = (docs: DemoDoc[]) => [...docs].sort((a, b) => a.day - b.day || a.id - b.id);
const NOV = { from: dayOf(2026, 11, 1), to: dayOf(2026, 11, 30), prevFrom: dayOf(2026, 10, 1), prevTo: dayOf(2026, 10, 31), isMonth: true };

describe("amounts (FR-SYS-204)", () => {
  it("are invoices net of credit notes, also by type and supplier (AC-FR-SYS-204-01)", () => {
    const docs = sorted([
      doc({ amount: 9_000_000, party: "A", prod: "RAW" }),
      doc({ amount: 4_500_000, party: "B", prod: "SPARE" }),
      doc({ type: "CN", amount: 400_000, party: "A", prod: "RAW" }),
      doc({ type: "PO", amount: 7_000_000, party: "A" }), // orders are not spend
      doc({ cat: "SAL", amount: 1_000_000, party: "C", prod: "FG" }), // other side
      doc({ amount: 99, day: dayOf(2026, 12, 1) }), // outside the period
    ]);
    const s = catSummary(docs, "EXP", NOV.from, NOV.to, "ALL");
    expect(s.amount).toBe(13_100_000);
    expect(s.byProd).toEqual({ RAW: 8_600_000, SPARE: 4_500_000 });
    expect(s.byParty).toEqual({ A: 8_600_000, B: 4_500_000 });
    expect(s.list).toHaveLength(4);
  });

  it("count only the chosen site", () => {
    const docs = sorted([doc({ site: "HQ", amount: 10 }), doc({ site: "RYG", amount: 20 })]);
    expect(catSummary(docs, "EXP", NOV.from, NOV.to, "RYG").amount).toBe(20);
    expect(inRange(docs, NOV.from, NOV.to, "ALL")).toHaveLength(2);
  });

  it("rank the top entries by amount", () => {
    expect(topN({ a: 1, b: 3, c: 2 }, 2)).toEqual([["b", 3], ["c", 2]]);
  });
});

describe("monthly trend (FR-SYS-204)", () => {
  it("gives 12 months, null before the data and after today", () => {
    const docs = sorted([doc({ day: dayOf(2026, 1, 5), amount: 5 }), doc({ day: dayOf(2026, 3, 5), amount: 7 })]);
    const v = monthlyAmounts(docs, "EXP", 2026, { today: dayOf(2026, 3, 20), start: dayOf(2026, 1, 1), site: "ALL" });
    expect(v).toEqual([5, 0, 7, null, null, null, null, null, null, null, null, null]);
    const before = monthlyAmounts(docs, "EXP", 2025, { today: dayOf(2026, 3, 20), start: dayOf(2026, 1, 1), site: "ALL" });
    expect(before.every((x) => x === null)).toBe(true);
  });
});

describe("document trend (FR-SYS-203)", () => {
  it("groups up to 100 days by week of the period, against the previous period (AC-FR-SYS-203-01)", () => {
    const docs = sorted([
      doc({ day: dayOf(2026, 11, 1) }), doc({ day: dayOf(2026, 11, 8) }), doc({ day: dayOf(2026, 11, 30) }),
      doc({ day: dayOf(2026, 10, 2) }),
    ]);
    const tr = docTrend(docs, NOV, "ALL", dayOf(2024, 12, 1));
    expect(tr.unit).toBe("week");
    expect(tr.current).toEqual([1, 1, 0, 0, 1]);
    expect(tr.previous).toEqual([1, 0, 0, 0, 0]);
  });

  it("groups longer periods by month, against the same months a year earlier", () => {
    const p = { from: dayOf(2026, 1, 1), to: dayOf(2026, 6, 15), prevFrom: dayOf(2025, 1, 1), prevTo: dayOf(2025, 6, 15), isMonth: false };
    const docs = sorted([doc({ day: dayOf(2025, 6, 10) }), doc({ day: dayOf(2025, 6, 20) }), doc({ day: dayOf(2026, 6, 1) })]);
    const tr = docTrend(docs, p, "ALL", dayOf(2024, 12, 1));
    expect(tr.unit).toBe("month");
    expect(tr.labels).toEqual([1, 2, 3, 4, 5, 6]);
    expect(tr.current).toEqual([0, 0, 0, 0, 0, 1]);
    expect(tr.previous).toEqual([0, 0, 0, 0, 0, 1]); // 20 June is past 15 June
  });
});

describe("receivables (FR-SYS-205)", () => {
  // issued 10 Sep, due 10 Oct, paid 20 Nov
  const inv = doc({ cat: "SAL", prod: "FG", day: dayOf(2026, 9, 10), due: dayOf(2026, 10, 10), paidDay: dayOf(2026, 11, 20), amount: 1000 });

  it("age on the period's last day (AC-FR-SYS-205-01)", () => {
    const oct = dayOf(2026, 10, 31);
    expect(outstanding([inv], oct, "ALL")).toEqual([inv]);
    expect(agingOf(inv, oct)).toBe("A1");
    expect(payState(inv, oct)).toBe("LATE");
    expect(arAging([inv], oct, "ALL")).toEqual({ A0: 0, A1: 1000, A2: 0, A3: 0, total: 1000 });
    const nov = dayOf(2026, 11, 30);
    expect(outstanding([inv], nov, "ALL")).toEqual([]);
    expect(payState(inv, nov)).toBe("PAID");
    expect(arAging([inv], nov, "ALL").total).toBe(0);
  });

  it("is outstanding before the due date and on time", () => {
    expect(payState(inv, dayOf(2026, 9, 30))).toBe("UNPAID");
    expect(agingOf(inv, dayOf(2026, 10, 10))).toBe("A0");
    expect(agingOf(inv, dayOf(2026, 12, 9))).toBe("A2");
    expect(agingOf(inv, dayOf(2026, 12, 10))).toBe("A3");
  });
});

describe("transaction rows (FR-SYS-206, FR-SYS-208)", () => {
  it("are the side's documents in the period, newest first, by tab and filters", () => {
    const docs = sorted([
      doc({ type: "PO", poStatus: "OVERDUE", day: dayOf(2026, 11, 2) }),
      doc({ type: "PO", poStatus: "COMPLETED", day: dayOf(2026, 11, 5) }),
      doc({ type: "INV", day: dayOf(2026, 11, 9), party: "B" }),
      doc({ type: "GRN", day: dayOf(2026, 11, 9), prod: "RAW" }),
    ]);
    const all = transactionRows(docs, "EXP", NOV, "ALL", "ALL", {});
    expect(all.map((d) => d.type)).toEqual(["GRN", "INV", "PO", "PO"]);
    expect(transactionRows(docs, "EXP", NOV, "ALL", "PO", { po: "OVERDUE" })).toHaveLength(1);
    expect(transactionRows(docs, "EXP", NOV, "ALL", "ALL", { party: "B" })).toHaveLength(1);
    // a type filter keeps the money documents of that type (what the share is made of)
    expect(transactionRows(docs, "EXP", NOV, "ALL", "ALL", { prod: "RAW" }).map((d) => d.type)).toEqual(["INV"]);
    expect(poStatusCounts(all)).toEqual({ COMPLETED: 1, PARTIAL: 0, OVERDUE: 1, OPEN: 0 });
  });

  it("with an age filter are the invoices outstanding on the last day, whenever issued (AC-FR-SYS-208-02)", () => {
    const old = doc({ cat: "SAL", prod: "FG", day: dayOf(2026, 8, 1), due: dayOf(2026, 8, 31), paidDay: Infinity });
    const recent = doc({ cat: "SAL", prod: "FG", day: dayOf(2026, 11, 20), due: dayOf(2026, 12, 20), paidDay: dayOf(2026, 12, 5) });
    const docs = sorted([old, recent]);
    expect(transactionRows(docs, "SAL", NOV, "ALL", "INV", { aging: "GT60" })).toEqual([old]);
    expect(transactionRows(docs, "SAL", NOV, "ALL", "INV", { aging: "A0" })).toEqual([recent]);
  });
});

describe("on the generated data", () => {
  const today = dayOf(2026, 12, 23);
  const docs = generateDemoDocs(today);
  const nov = resolvePeriod({ kind: "month", year: 2026, month: 11 }, today, dayOf(2024, 12, 1));

  it("the aging buckets add up to the outstanding total", () => {
    const a = arAging(docs, nov.to, "ALL");
    expect(a.A0 + a.A1 + a.A2 + a.A3).toBeCloseTo(a.total, 2);
    expect(outstanding(docs, nov.to, "ALL").reduce((s, d) => s + d.amount, 0)).toBeCloseTo(a.total, 2);
  });

  it("the sites add up to all sites", () => {
    const all = catSummary(docs, "SAL", nov.from, nov.to, "ALL").amount;
    const parts = (["HQ", "RYG", "CBI"] as const).reduce((s, site) => s + catSummary(docs, "SAL", nov.from, nov.to, site).amount, 0);
    expect(parts).toBeCloseTo(all, 2);
  });
});
