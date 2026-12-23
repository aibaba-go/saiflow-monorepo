/** Deterministic mock documents for the demo dashboards (FR-SYS-202), ported from the
 * published demo page: monthly volumes and amounts that grow with seasonality, Zipf-weighted
 * suppliers and customers, and workflow / PO / payment states that depend on age. The same
 * `today` always gives the same documents. */
import { daysInMonth, dayOf, weekdayOf, ymdOf } from "./dates";
import type { DemoCat, DemoDoc, DemoLineItem, DemoLineItems, DemoProd, DemoSite, DemoStatus, DemoType, PoStatus } from "./types";

const SEED = 20261123;
const MONTHS_BACK = 24;

export const SUPPLIERS = [
  "Siri Metal Works Co., Ltd.", "Pattana Plastics Co., Ltd.", "Lanna Packaging Co., Ltd.",
  "Ratchada Chemicals Co., Ltd.", "Bangna Bearings Co., Ltd.", "Chonburi Industrial Gas Co., Ltd.",
  "Thonburi Electric Parts Co., Ltd.", "Samut Freight Services Co., Ltd.", "Nakhon Cartons Co., Ltd.",
  "Udom Tools Co., Ltd.", "Prasert Office Supply Co., Ltd.", "Rayong Resin Co., Ltd.",
  "Wiset Engineering Service Co., Ltd.", "Sukchai Lubricants Co., Ltd.",
] as const;
export const CUSTOMERS = [
  "Eastern Auto Assembly Co., Ltd.", "Mekong Home Appliances Co., Ltd.", "Chao Phraya Agro Machinery Co., Ltd.",
  "Pinklao Furniture Co., Ltd.", "Korat Food Processing Co., Ltd.", "Ayutthaya Motor Parts Co., Ltd.",
  "Doi Suthep Craft Export Co., Ltd.", "Andaman Marine Supply Co., Ltd.", "Lamphun Electronics Co., Ltd.",
  "Saraburi Building Materials Co., Ltd.", "Nonthaburi Retail Group Co., Ltd.", "Hat Yai Rubber Products Co., Ltd.",
] as const;

type Weighted<T> = readonly (readonly [T, number])[];
const CATS: Weighted<DemoCat> = [["EXP", 44], ["SAL", 46], ["OTH", 10]];
const TYPES: Record<DemoCat, Weighted<DemoType>> = {
  EXP: [["PO", 25], ["GRN", 20], ["INV", 35], ["RCPT", 12], ["CN", 8]],
  SAL: [["SO", 28], ["DN", 27], ["INV", 35], ["RCPT", 10]],
  OTH: [["QT", 55], ["OTH", 45]],
};
/** Expense types and product categories, in display order. */
export const PRODUCTS: Record<"EXP" | "SAL", Weighted<DemoProd>> = {
  EXP: [["RAW", 48], ["SPARE", 22], ["CONSUM", 14], ["SERVICE", 10], ["OTHERP", 6]],
  SAL: [["FG", 42], ["SPARE", 24], ["SERVICE", 15], ["CONSUM", 12], ["OTHERP", 7]],
};
export const SITE_KEYS: readonly DemoSite[] = ["HQ", "RYG", "CBI"];
const SITES: Weighted<DemoSite> = [["HQ", 55], ["RYG", 30], ["CBI", 15]];
const PREFIX: Record<DemoType, string> = { INV: "INV", DN: "DO", PO: "PO", SO: "SO", GRN: "GRN", RCPT: "RC", CN: "CN", QT: "QT", OTH: "DOC" };
/** relative size of each document type's amount */
const BASE: Record<DemoType, number> = { INV: 1, PO: 1.1, SO: 1.15, DN: 0.9, GRN: 0.85, RCPT: 0.8, CN: 0.09, QT: 0.7, OTH: 0.3 };
const SEASON = [0.95, 0.9, 1.05, 0.85, 1, 1, 1.02, 1.05, 1, 1.03, 1.04, 1];
const SEASON_AMOUNT = [0.97, 0.93, 1.04, 0.88, 1, 0.99, 1.01, 1.04, 1, 1.02, 1.05, 1];

/** mulberry32 */
function random(seed: number): () => number {
  let s = seed;
  return () => {
    s = (s + 0x6d2b79f5) | 0;
    let q = Math.imul(s ^ (s >>> 15), 1 | s);
    q = (q + Math.imul(q ^ (q >>> 7), 61 | q)) ^ q;
    return ((q ^ (q >>> 14)) >>> 0) / 4294967296;
  };
}

function pickIndex(r: () => number, weights: readonly number[]): number {
  let sum = 0;
  for (const w of weights) sum += w;
  let x = r() * sum;
  for (let i = 0; i < weights.length; i++) {
    x -= weights[i]!;
    if (x < 0) return i;
  }
  return weights.length - 1;
}

function pick<T>(r: () => number, pairs: Weighted<T>): T {
  return pairs[pickIndex(r, pairs.map((p) => p[1]))]![0];
}

function gauss(r: () => number): number {
  let u = 0;
  let v = 0;
  while (u === 0) u = r();
  while (v === 0) v = r();
  return Math.sqrt(-2 * Math.log(u)) * Math.cos(2 * Math.PI * v);
}

const zipf = (n: number) => Array.from({ length: n }, (_, i) => 1 / Math.pow(i + 1, 0.8));
const SUPPLIER_W = zipf(SUPPLIERS.length);
const CUSTOMER_W = zipf(CUSTOMERS.length);

/** A stable 13-digit Thai-style tax ID per company. */
export function taxIdOf(name: string): string {
  let h = 7;
  for (const c of name) h = (h * 31 + c.charCodeAt(0)) >>> 0;
  return "0" + String(100_000_000_000 + (h % 900_000_000_000));
}

/** The first day of the data: the first of the month 24 months before today's month. */
export function dataStart(today: number): number {
  const [y, m] = ymdOf(today);
  const months = y * 12 + (m - 1) - MONTHS_BACK;
  return dayOf(Math.floor(months / 12), (months % 12) + 1, 1);
}

type Draft = Omit<DemoDoc, "no" | "amount" | "status" | "exported"> & { raw: number };

function ageStatus(r: () => number, age: number): DemoStatus {
  if (age <= 2) return pick<DemoStatus>(r, [["PROCESSING", 35], ["REVIEW", 25], ["COMPLETED", 40]]);
  if (age <= 7) return pick<DemoStatus>(r, [["COMPLETED", 85], ["REVIEW", 10], ["PROCESSING", 5]]);
  return r() < 0.992 ? "COMPLETED" : "REVIEW";
}

function poStatusFor(r: () => number, age: number): PoStatus {
  if (age > 45) return pick<PoStatus>(r, [["COMPLETED", 90], ["PARTIAL", 4], ["OVERDUE", 6]]);
  if (age > 15) return pick<PoStatus>(r, [["COMPLETED", 60], ["PARTIAL", 20], ["OVERDUE", 12], ["OPEN", 8]]);
  return pick<PoStatus>(r, [["OPEN", 50], ["PARTIAL", 25], ["COMPLETED", 20], ["OVERDUE", 5]]);
}

function generate(today: number): DemoDoc[] {
  const r = random(SEED);
  const out: DemoDoc[] = [];
  const [sy, sm] = ymdOf(dataStart(today));
  let id = 0;
  for (let idx = 0; idx <= MONTHS_BACK; idx++) {
    const months = sy * 12 + (sm - 1) + idx;
    const y = Math.floor(months / 12);
    const m = (months % 12) + 1;
    const days = daysInMonth(y, m);
    const first = dayOf(y, m, 1);
    const last = Math.min(first + days - 1, today);
    if (last < first) break;
    const avail = last - first + 1;
    const frac = avail / days;
    const count = Math.round(1500 * Math.pow(1.022, idx) * SEASON[m - 1]! * (0.96 + 0.08 * r()) * frac);
    const dayWeights = Array.from({ length: avail }, (_, d) => {
      const wd = weekdayOf(first + d);
      return wd === 0 ? 0.15 : wd === 6 ? 0.5 : 1;
    });
    const month: Draft[] = [];
    for (let i = 0; i < count; i++) {
      const cat = pick(r, CATS);
      const type = pick(r, TYPES[cat]);
      const supplier = () => SUPPLIERS[pickIndex(r, SUPPLIER_W)]!;
      const customer = () => CUSTOMERS[pickIndex(r, CUSTOMER_W)]!;
      const party = cat === "EXP" ? supplier() : cat === "SAL" ? customer() : r() < 0.5 ? supplier() : customer();
      const draft: Draft = {
        id: ++id, day: first + pickIndex(r, dayWeights), cat, type, party, taxId: taxIdOf(party),
        raw: BASE[type] * Math.exp(0.85 * gauss(r)), site: pick(r, SITES),
      };
      if (cat !== "OTH") draft.prod = pick(r, PRODUCTS[cat]);
      month.push(draft);
    }
    month.sort((a, b) => a.day - b.day || a.id - b.id);
    // scale each side so that its net invoice amount meets the month's target
    const factor: Record<DemoCat, number> = { EXP: 1, SAL: 1, OTH: 1 };
    for (const c of ["EXP", "SAL"] as const) {
      let net = 0;
      for (const x of month) if (x.cat === c) net += x.type === "INV" ? x.raw : x.type === "CN" ? -x.raw : 0;
      const target = (c === "EXP" ? 7.2e6 * Math.pow(1.025, idx) : 10.8e6 * Math.pow(1.026, idx))
        * SEASON_AMOUNT[m - 1]! * (0.97 + 0.06 * r()) * frac;
      factor[c] = net > 0 ? target / net : 1;
    }
    factor.OTH = (factor.EXP + factor.SAL) / 2;
    const yymm = String(y).slice(2) + String(m).padStart(2, "0");
    const seq: Partial<Record<DemoType, number>> = {};
    for (const { raw, ...x } of month) {
      const n = (seq[x.type] ?? 0) + 1;
      seq[x.type] = n;
      const age = today - x.day;
      const status = ageStatus(r, age);
      const doc: DemoDoc = {
        ...x,
        no: `${PREFIX[x.type]}-${yymm}-${String(n).padStart(5, "0")}`,
        amount: Math.max(1, Math.round(raw * factor[x.cat] * 100)) / 100,
        status,
        exported: status === "COMPLETED" && r() < 0.5,
      };
      if (x.cat === "EXP" && x.type === "PO") doc.poStatus = poStatusFor(r, age);
      if (x.type === "INV" || x.type === "PO" || x.type === "SO") doc.due = x.day + 30;
      if (x.cat === "SAL" && x.type === "INV") {
        const p = r();
        doc.paidDay = p < 0.02 ? Infinity
          : p < 0.12 ? x.day + 50 + Math.floor(r() * 50)
            : x.day + 7 + Math.floor(55 * Math.pow(r(), 1.3));
      }
      out.push(doc);
    }
  }
  return out;
}

let cached: { today: number; docs: DemoDoc[] } | null = null;

/** All mock documents up to `today`, sorted by day; cached for the day. */
export function generateDemoDocs(today: number, { cache = true }: { cache?: boolean } = {}): DemoDoc[] {
  if (cache && cached?.today === today) return cached.docs;
  const docs = generate(today);
  if (cache) cached = { today, docs };
  return docs;
}

const ITEMS: Record<DemoProd, readonly string[]> = {
  RAW: ["Cold-rolled steel sheet 1.2 mm", "HDPE resin pellets", "Aluminium bar 6061", "Copper wire 2.5 mm²"],
  SPARE: ["Bearing 6205-2RS", "V-belt B-52", "Hydraulic seal kit", "Proximity sensor M12"],
  CONSUM: ["Cutting oil 20 L", "Welding wire 0.8 mm", "Nitrile gloves (box of 100)", "Stretch film 500 mm"],
  SERVICE: ["Preventive maintenance service", "Machine calibration", "Transport service", "Waste disposal service"],
  FG: ["Steel bracket SB-40", "Plastic housing PH-12", "Control box CB-3", "Pallet rack PR-200"],
  OTHERP: ["Office supplies", "Miscellaneous items"],
};

/** The document's lines, computed in satang so every total is exact: the lines add up to
 * the subtotal and subtotal + VAT 7% = amount (FR-SYS-209). Same document, same lines. */
export function lineItems(doc: DemoDoc): DemoLineItems {
  const r = random(doc.id * 7919 + 17);
  const amount = Math.round(doc.amount * 100);
  const subtotal = Math.round(amount / 1.07);
  const pool = ITEMS[doc.prod ?? "OTHERP"];
  const n = Math.max(1, Math.min(1 + Math.floor(r() * 4), pool.length, subtotal));
  const weights = Array.from({ length: n }, () => 0.3 + r());
  const sum = weights.reduce((a, b) => a + b, 0);
  const items: DemoLineItem[] = [];
  let left = subtotal;
  for (let i = 0; i < n; i++) {
    const description = pool[(i + doc.id) % pool.length]!;
    const linesAfter = n - 1 - i;
    if (linesAfter === 0) {
      items.push({ description, qty: 1, unitPrice: left / 100, total: left / 100 });
      break;
    }
    // keep at least 1 satang for each later line
    const target = Math.min(Math.max(1, Math.floor((subtotal * weights[i]!) / sum)), left - linesAfter);
    const qty = Math.min(1 + Math.floor(r() * 40), target);
    const unit = Math.floor(target / qty);
    items.push({ description, qty, unitPrice: unit / 100, total: (unit * qty) / 100 });
    left -= unit * qty;
  }
  return { items, subtotal: subtotal / 100, vat: (amount - subtotal) / 100 };
}
