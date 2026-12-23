/** AI insights, recommendations and reminders of the demo dashboards, computed from the
 * mock documents (FR-SYS-203–205, FR-SYS-208). They carry raw values; the pages format
 * and translate them. Each target shows exactly the documents its numbers count. */
import { catSummary, inRange, mainDriver, outstanding, topN, transactionRows, type SiteFilter } from "./aggregate";
import { daysInMonth, dayOf, ymdOf } from "./dates";
import { resolvePeriod, type Period } from "./period";
import type { DemoDoc, DemoProd, DemoTarget } from "./types";

export interface InsightContext {
  docs: readonly DemoDoc[];
  period: Period;
  site: SiteFilter;
  start: number;
  today: number;
}

export interface InsightVars {
  up?: boolean;
  /** a share or a change, 0.25 = 25% */
  pct?: number;
  /** THB */
  amount?: number;
  n?: number;
  prod?: DemoProd;
  party?: string;
}

export type InsightTone = "ok" | "warn" | "bad" | "info";
export type InsightIcon = "trend" | "alert" | "target" | "check";

export interface Insight {
  id: "salesChange" | "spendChange" | "risk" | "exportShare" | "poOverdue" | "topSupplier" | "top3";
  tone: InsightTone;
  icon: InsightIcon;
  vars: InsightVars;
  target: DemoTarget;
}

export interface Recommendation {
  id: "e1" | "e2" | "e3" | "s1" | "s2" | "s3" | "s4";
  vars: InsightVars;
}

export interface Reminder {
  id: "review" | "poOverdue" | "late";
  n: number;
  target: DemoTarget;
}

const sum = (docs: readonly DemoDoc[]) => docs.reduce((s, d) => s + d.amount, 0);

function change(ctx: InsightContext, cat: "EXP" | "SAL", fallback: DemoProd): InsightVars {
  const { docs, period, site } = ctx;
  const cur = catSummary(docs, cat, period.from, period.to, site);
  const prev = catSummary(docs, cat, period.prevFrom, period.prevTo, site);
  const up = cur.amount >= prev.amount;
  const delta = Math.abs(cur.amount - prev.amount);
  return {
    up,
    pct: prev.amount ? delta / prev.amount : 0,
    amount: delta,
    prod: mainDriver(cur.byProd, prev.byProd, up) ?? fallback,
  };
}

function salesChange(ctx: InsightContext): Insight {
  const vars = change(ctx, "SAL", "FG");
  return { id: "salesChange", tone: vars.up ? "ok" : "bad", icon: "trend", vars, target: { view: "sales", filters: { prod: vars.prod } } };
}

/** Sales invoices unpaid for over 60 days on the period's last day. */
function risk(ctx: InsightContext): Insight {
  const rows = transactionRows(ctx.docs, "SAL", ctx.period, ctx.site, "INV", { aging: "GT60" });
  return {
    id: "risk", tone: "warn", icon: "alert",
    vars: { n: rows.length, amount: sum(rows) },
    target: { view: "sales", tab: "INV", filters: { aging: "GT60" } },
  };
}

export function overviewInsights(ctx: InsightContext): Insight[] {
  const done = inRange(ctx.docs, ctx.period.from, ctx.period.to, ctx.site).filter((d) => d.status === "COMPLETED");
  const exported = done.filter((d) => d.exported).length;
  return [
    salesChange(ctx),
    risk(ctx),
    { id: "exportShare", tone: "info", icon: "check", vars: { pct: done.length ? exported / done.length : 0 }, target: { view: "overview", highlight: "exported" } },
  ];
}

export function expenseInsights(ctx: InsightContext): Insight[] {
  const vars = change(ctx, "EXP", "RAW");
  const overdue = transactionRows(ctx.docs, "EXP", ctx.period, ctx.site, "PO", { po: "OVERDUE" });
  const s = catSummary(ctx.docs, "EXP", ctx.period.from, ctx.period.to, ctx.site);
  const [top] = topN(s.byParty, 1);
  return [
    // more spend is a warning, less is good
    { id: "spendChange", tone: vars.up ? "warn" : "ok", icon: "trend", vars, target: { view: "expense", filters: { prod: vars.prod } } },
    { id: "poOverdue", tone: "bad", icon: "alert", vars: { n: overdue.length, amount: sum(overdue) }, target: { view: "expense", tab: "PO", filters: { po: "OVERDUE" } } },
    {
      id: "topSupplier", tone: "ok", icon: "target",
      vars: { party: top?.[0] ?? "", pct: top && s.amount ? top[1] / s.amount : 0 },
      target: { view: "expense", filters: top ? { party: top[0] } : {} },
    },
  ];
}

export function salesInsights(ctx: InsightContext): Insight[] {
  const s = catSummary(ctx.docs, "SAL", ctx.period.from, ctx.period.to, ctx.site);
  const top3 = topN(s.byParty, 3);
  return [
    salesChange(ctx),
    risk(ctx),
    {
      id: "top3", tone: "info", icon: "target",
      vars: { pct: s.amount ? top3.reduce((a, [, v]) => a + v, 0) / s.amount : 0 },
      target: { view: "sales", filters: top3[0] ? { party: top3[0][0] } : {} },
    },
  ];
}

export function expenseRecommendations(ctx: InsightContext): Recommendation[] {
  const s = catSummary(ctx.docs, "EXP", ctx.period.from, ctx.period.to, ctx.site);
  const top3 = topN(s.byParty, 3).reduce((a, [, v]) => a + v, 0);
  const [biggest] = topN(s.byProd, 1);
  return [
    { id: "e1", vars: { amount: top3 * 0.03 } },
    { id: "e2", vars: {} },
    { id: "e3", vars: { prod: biggest?.[0] ?? "RAW" } },
  ];
}

export function salesRecommendations(ctx: InsightContext): Recommendation[] {
  const late = risk(ctx).vars;
  const current = catSummary(ctx.docs, "SAL", ctx.period.from, ctx.period.to, ctx.site).amount;
  // next month: the average of the three whole months before the period's month, +4%
  const [y, m] = ymdOf(ctx.period.to);
  const months: number[] = [];
  for (let k = 1; k <= 3; k++) {
    const n = y * 12 + (m - 1) - k;
    const yy = Math.floor(n / 12);
    const mm = (n % 12) + 1;
    const first = dayOf(yy, mm, 1);
    if (first >= ctx.start) months.push(catSummary(ctx.docs, "SAL", first, dayOf(yy, mm, daysInMonth(yy, mm)), ctx.site).amount);
  }
  const forecast = months.length ? (months.reduce((a, b) => a + b, 0) / months.length) * 1.04 : current;
  return [
    { id: "s1", vars: { n: late.n, amount: late.amount } },
    { id: "s2", vars: {} },
    { id: "s3", vars: {} },
    { id: "s4", vars: { amount: forecast, up: forecast >= current, pct: current ? Math.abs(forecast - current) / current : 0 } },
  ];
}

/** The page's demo reminders (not the real notifications), counted as of today; each target
 * opens the period in which its table shows exactly that count. */
export function reminders(docs: readonly DemoDoc[], today: number, start: number, site: SiteFilter): Reminder[] {
  const [y, m] = ymdOf(today);
  const last3 = resolvePeriod({ kind: "last3" }, today, start);
  const review = docs.filter((d) => d.status !== "COMPLETED" && (site === "ALL" || d.site === site)).length;
  const po = transactionRows(docs, "EXP", last3, site, "PO", { po: "OVERDUE" }).length;
  const late = outstanding(docs, today, site).filter((d) => today - d.day > 60).length;
  return [
    { id: "review", n: review, target: { view: "overview" } },
    { id: "poOverdue", n: po, target: { view: "expense", tab: "PO", filters: { po: "OVERDUE" }, period: { kind: "last3" } } },
    { id: "late", n: late, target: { view: "sales", tab: "INV", filters: { aging: "GT60" }, period: { kind: "month", year: y, month: m } } },
  ];
}
