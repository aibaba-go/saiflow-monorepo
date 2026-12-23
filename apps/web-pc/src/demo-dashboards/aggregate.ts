/** Pure statistics over the mock documents (FR-SYS-203–208). Every function takes the
 * documents sorted by day, so tests can pass a small sample instead of the generator. */
import { daysInMonth, dayOf, ymdOf } from "./dates";
import type {
  AgingKey, DemoCat, DemoDoc, DemoFilters, DemoProd, DemoSite, DemoTab, PayState, PoStatus,
} from "./types";
import type { Period } from "./period";

export type SiteFilter = DemoSite | "ALL";

/** Invoices and credit notes carry the amounts; a credit note is subtracted. */
export const isMoney = (d: DemoDoc) => d.type === "INV" || d.type === "CN";
export const signedAmount = (d: DemoDoc) => (d.type === "CN" ? -d.amount : d.amount);

function firstIndex(docs: readonly DemoDoc[], day: number): number {
  let lo = 0;
  let hi = docs.length;
  while (lo < hi) {
    const mid = (lo + hi) >> 1;
    if (docs[mid]!.day < day) lo = mid + 1;
    else hi = mid;
  }
  return lo;
}

/** The documents dated from…to (inclusive) at the site. */
export function inRange(docs: readonly DemoDoc[], from: number, to: number, site: SiteFilter): DemoDoc[] {
  const out: DemoDoc[] = [];
  for (let i = firstIndex(docs, from); i < docs.length && docs[i]!.day <= to; i++) {
    const d = docs[i]!;
    if (site === "ALL" || d.site === site) out.push(d);
  }
  return out;
}

export interface CatSummary {
  /** all the side's documents in the period */
  list: DemoDoc[];
  /** invoices net of credit notes */
  amount: number;
  byProd: Partial<Record<DemoProd, number>>;
  byParty: Record<string, number>;
}

export function catSummary(docs: readonly DemoDoc[], cat: DemoCat, from: number, to: number, site: SiteFilter): CatSummary {
  const list = inRange(docs, from, to, site).filter((d) => d.cat === cat);
  let amount = 0;
  const byProd: Partial<Record<DemoProd, number>> = {};
  const byParty: Record<string, number> = {};
  for (const d of list) {
    if (!isMoney(d)) continue;
    const v = signedAmount(d);
    amount += v;
    if (d.prod) byProd[d.prod] = (byProd[d.prod] ?? 0) + v;
    byParty[d.party] = (byParty[d.party] ?? 0) + v;
  }
  return { list, amount, byProd, byParty };
}

export function topN<K extends string>(values: Partial<Record<K, number>>, n: number): [K, number][] {
  return (Object.entries(values) as [K, number][]).sort((a, b) => b[1] - a[1]).slice(0, n);
}

/** The key whose amount grew the most (or fell the most when `up` is false). */
export function mainDriver<K extends string>(current: Partial<Record<K, number>>, previous: Partial<Record<K, number>>, up: boolean): K | null {
  let best: K | null = null;
  let bestDelta = 0;
  const keys = new Set([...Object.keys(current), ...Object.keys(previous)] as K[]);
  for (const k of keys) {
    const delta = ((current[k] ?? 0) - (previous[k] ?? 0)) * (up ? 1 : -1);
    if (delta > bestDelta) {
      bestDelta = delta;
      best = k;
    }
  }
  return best;
}

/** The side's net amount for each month of `year`; null before the data or after today. */
export function monthlyAmounts(
  docs: readonly DemoDoc[], cat: DemoCat, year: number,
  { today, start, site }: { today: number; start: number; site: SiteFilter },
): (number | null)[] {
  return Array.from({ length: 12 }, (_, i) => {
    const first = dayOf(year, i + 1, 1);
    const last = dayOf(year, i + 1, daysInMonth(year, i + 1));
    if (first > today || last < start) return null;
    return catSummary(docs, cat, first, Math.min(last, today), site).amount;
  });
}

/** The same calendar date one year earlier (29 Feb → 28 Feb). */
function yearBefore(day: number): number {
  const [y, m, d] = ymdOf(day);
  return dayOf(y - 1, m, Math.min(d, daysInMonth(y - 1, m)));
}

export interface DocTrend {
  unit: "week" | "month";
  /** week number in the period (1…) or calendar month (1–12) */
  labels: number[];
  current: number[];
  /** null where the comparison lies before the data */
  previous: (number | null)[];
}

/** Document counts: by week of the period up to 100 days (against the same weeks of the
 * comparison period), otherwise by month (against the same dates a year earlier). */
export function docTrend(docs: readonly DemoDoc[], period: Period, site: SiteFilter, start: number): DocTrend {
  const length = period.to - period.from + 1;
  if (length <= 100) {
    const weeks = Math.ceil(length / 7);
    const current = Array<number>(weeks).fill(0);
    const previous = Array<number>(weeks).fill(0);
    for (const d of inRange(docs, period.from, period.to, site)) current[Math.floor((d.day - period.from) / 7)]!++;
    for (const d of inRange(docs, period.prevFrom, period.prevTo, site)) {
      const k = Math.floor((d.day - period.prevFrom) / 7);
      if (k < weeks) previous[k]!++;
    }
    return { unit: "week", labels: current.map((_, i) => i + 1), current, previous };
  }
  const labels: number[] = [];
  const current: number[] = [];
  const previous: (number | null)[] = [];
  let [y, m] = ymdOf(period.from);
  for (;;) {
    const first = Math.max(dayOf(y, m, 1), period.from);
    if (first > period.to) break;
    const last = Math.min(dayOf(y, m, daysInMonth(y, m)), period.to);
    labels.push(m);
    current.push(inRange(docs, first, last, site).length);
    const pFirst = yearBefore(first);
    previous.push(pFirst < start ? null : inRange(docs, pFirst, yearBefore(last), site).length);
    [y, m] = m === 12 ? [y + 1, 1] : [y, m + 1];
  }
  return { unit: "month", labels, current, previous };
}

export function poStatusCounts(list: readonly DemoDoc[]): Record<PoStatus, number> {
  const counts: Record<PoStatus, number> = { COMPLETED: 0, PARTIAL: 0, OVERDUE: 0, OPEN: 0 };
  for (const d of list) if (d.poStatus) counts[d.poStatus]++;
  return counts;
}

/** A sales invoice's payment state on day `ref`. */
export function payState(d: DemoDoc, ref: number): PayState {
  if ((d.paidDay ?? Infinity) <= ref) return "PAID";
  return d.due !== undefined && ref > d.due ? "LATE" : "UNPAID";
}

/** Days since the invoice date on day `ref`, bucketed. */
export function agingOf(d: DemoDoc, ref: number): AgingKey {
  const age = ref - d.day;
  return age <= 30 ? "A0" : age <= 60 ? "A1" : age <= 90 ? "A2" : "A3";
}

/** Sales invoices issued by `ref` and still unpaid on it, whenever they were issued. */
export function outstanding(docs: readonly DemoDoc[], ref: number, site: SiteFilter): DemoDoc[] {
  const out: DemoDoc[] = [];
  for (let i = 0; i < docs.length && docs[i]!.day <= ref; i++) {
    const d = docs[i]!;
    if (d.paidDay !== undefined && d.paidDay > ref && (site === "ALL" || d.site === site)) out.push(d);
  }
  return out;
}

export function arAging(docs: readonly DemoDoc[], ref: number, site: SiteFilter): Record<AgingKey, number> & { total: number } {
  const out = { A0: 0, A1: 0, A2: 0, A3: 0, total: 0 };
  for (const d of outstanding(docs, ref, site)) {
    out[agingOf(d, ref)] += d.amount;
    out.total += d.amount;
  }
  return out;
}

/** The transaction table: the side's documents in the period (with an age filter: the
 * invoices outstanding on its last day, as the aging chart counts them), by tab and
 * filters, newest first (FR-SYS-206, FR-SYS-208). */
export function transactionRows(
  docs: readonly DemoDoc[], cat: DemoCat, period: Period, site: SiteFilter, tab: DemoTab, filters: DemoFilters,
): DemoDoc[] {
  const { aging, party, prod, po } = filters;
  let rows = aging
    ? outstanding(docs, period.to, site).filter((d) => d.cat === cat)
    : inRange(docs, period.from, period.to, site).filter((d) => d.cat === cat);
  if (aging) rows = rows.filter((d) => (aging === "GT60" ? period.to - d.day > 60 : agingOf(d, period.to) === aging));
  if (tab !== "ALL") rows = rows.filter((d) => d.type === tab);
  if (party) rows = rows.filter((d) => d.party === party);
  if (prod) rows = rows.filter((d) => d.prod === prod && isMoney(d));
  if (po) rows = rows.filter((d) => d.poStatus === po);
  return rows.sort((a, b) => b.day - a.day || b.id - a.id);
}
