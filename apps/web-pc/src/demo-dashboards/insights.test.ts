import { describe, expect, it } from "vitest";

import { transactionRows } from "./aggregate";
import { dayOf } from "./dates";
import { expenseInsights, expenseRecommendations, overviewInsights, reminders, salesInsights, salesRecommendations, type InsightContext } from "./insights";
import { dataStart, generateDemoDocs } from "./mockData";
import { resolvePeriod } from "./period";
import type { DemoDoc } from "./types";

const TODAY = dayOf(2026, 12, 23);
const START = dataStart(TODAY);
const DOCS = generateDemoDocs(TODAY);
const NOV = resolvePeriod({ kind: "month", year: 2026, month: 11 }, TODAY, START);
const ctx: InsightContext = { docs: DOCS, period: NOV, site: "ALL", start: START, today: TODAY };

let nextId = 1;
function doc(over: Partial<DemoDoc>): DemoDoc {
  const id = nextId++;
  return {
    id, no: `X-${id}`, type: "INV", cat: "SAL", party: "A", taxId: "0100000000001", prod: "FG",
    day: dayOf(2026, 11, 10), amount: 100, site: "HQ", status: "COMPLETED", exported: false, ...over,
  };
}

describe("overview insights (FR-SYS-203, FR-SYS-208)", () => {
  const list = overviewInsights(ctx);

  it("are sales change, late-payment risk and export share, each with a target", () => {
    expect(list.map((i) => i.id)).toEqual(["salesChange", "risk", "exportShare"]);
    expect(list[0]!.target).toEqual({ view: "sales", filters: { prod: list[0]!.vars.prod } });
    expect(list[1]!.target).toEqual({ view: "sales", tab: "INV", filters: { aging: "GT60" } });
    expect(list[2]!.target).toEqual({ view: "overview", highlight: "exported" });
  });

  it("the risk count is the rows its target shows (AC-FR-SYS-208-02)", () => {
    const rows = transactionRows(DOCS, "SAL", NOV, "ALL", "INV", { aging: "GT60" });
    expect(list[1]!.vars.n).toBe(rows.length);
    expect(list[1]!.vars.n).toBeGreaterThan(0);
    expect(list[1]!.vars.amount).toBeCloseTo(rows.reduce((s, d) => s + d.amount, 0), 2);
  });

  it("names the category that moved sales most, and the direction", () => {
    const docs = [
      doc({ day: dayOf(2026, 10, 5), amount: 100, prod: "FG" }), doc({ day: dayOf(2026, 10, 6), amount: 100, prod: "SPARE" }),
      doc({ day: dayOf(2026, 11, 5), amount: 150, prod: "FG" }), doc({ day: dayOf(2026, 11, 6), amount: 400, prod: "SPARE" }),
    ];
    const [change] = overviewInsights({ ...ctx, docs });
    expect(change!.vars).toMatchObject({ up: true, pct: 1.75, amount: 350, prod: "SPARE" });
    expect(change!.tone).toBe("ok");
    // FG falls by 80, SPARE stays: FG is the main reason
    const [fall] = overviewInsights({ ...ctx, docs: [docs[0]!, docs[1]!, { ...docs[2]!, amount: 20 }, { ...docs[3]!, amount: 100 }] });
    expect(fall!.vars).toMatchObject({ up: false, prod: "FG" });
    expect(fall!.tone).toBe("bad");
  });

  it("the export share is of completed documents in the period", () => {
    // sorted by day, as the generator gives them
    const docs = [doc({ exported: true, day: dayOf(2026, 10, 1) }), doc({ exported: true }), doc({}), doc({ status: "REVIEW" })];
    expect(overviewInsights({ ...ctx, docs })[2]!.vars.pct).toBe(0.5);
  });
});

describe("expense insights and recommendations (FR-SYS-204)", () => {
  it("count overdue POs of the period and point at them", () => {
    const [, po, top] = expenseInsights(ctx);
    const rows = transactionRows(DOCS, "EXP", NOV, "ALL", "PO", { po: "OVERDUE" });
    expect(po!.vars.n).toBe(rows.length);
    expect(po!.target).toEqual({ view: "expense", tab: "PO", filters: { po: "OVERDUE" } });
    expect(top!.target.filters?.party).toBe(top!.vars.party);
    expect(top!.vars.pct).toBeGreaterThan(0);
    expect(top!.vars.pct).toBeLessThan(1);
  });

  it("recommend quotes worth 3% of the top 3 suppliers' spend, an alert and consolidation", () => {
    const docs = [
      doc({ cat: "EXP", party: "A", amount: 1000, prod: "RAW" }), doc({ cat: "EXP", party: "B", amount: 500, prod: "SPARE" }),
      doc({ cat: "EXP", party: "C", amount: 300, prod: "RAW" }), doc({ cat: "EXP", party: "D", amount: 100, prod: "RAW" }),
    ];
    const recs = expenseRecommendations({ ...ctx, docs });
    expect(recs.map((r) => r.id)).toEqual(["e1", "e2", "e3"]);
    expect(recs[0]!.vars.amount).toBeCloseTo(54, 6);
    expect(recs[2]!.vars.prod).toBe("RAW");
  });
});

describe("sales insights and recommendations (FR-SYS-205)", () => {
  it("give the top 3 customers' share and follow up the late invoices", () => {
    const [, risk, top3] = salesInsights(ctx);
    expect(top3!.vars.pct).toBeGreaterThan(0.3);
    expect(top3!.vars.pct).toBeLessThan(0.8);
    const recs = salesRecommendations(ctx);
    expect(recs.map((r) => r.id)).toEqual(["s1", "s2", "s3", "s4"]);
    expect(recs[0]!.vars).toMatchObject({ n: risk!.vars.n, amount: risk!.vars.amount });
    expect(recs[3]!.vars.amount).toBeGreaterThan(0);
  });
});

describe("demo reminders (FR-SYS-208, Decision 4)", () => {
  it("count documents in review, overdue POs and invoices unpaid for over 60 days today", () => {
    const r = reminders(DOCS, TODAY, START, "ALL");
    expect(r.map((x) => x.id)).toEqual(["review", "poOverdue", "late"]);
    expect(r[0]!.n).toBe(DOCS.filter((d) => d.status !== "COMPLETED").length);
    expect(r[1]!.target).toMatchObject({ view: "expense", tab: "PO", filters: { po: "OVERDUE" } });
    expect(r[2]!.target).toMatchObject({ view: "sales", tab: "INV", filters: { aging: "GT60" } });
    for (const x of r) expect(x.n).toBeGreaterThan(0);
    // each count is what its target shows
    const last3 = resolvePeriod({ kind: "last3" }, TODAY, START);
    expect(r[1]!.n).toBe(transactionRows(DOCS, "EXP", last3, "ALL", "PO", { po: "OVERDUE" }).length);
    const dec = resolvePeriod({ kind: "month", year: 2026, month: 12 }, TODAY, START);
    expect(r[2]!.n).toBe(transactionRows(DOCS, "SAL", dec, "ALL", "INV", { aging: "GT60" }).length);
  });
});
