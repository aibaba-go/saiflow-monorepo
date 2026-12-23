import { describe, expect, it } from "vitest";

import { bangkokToday, dayOf, ymdOf } from "./dates";
import { dataStart, generateDemoDocs, lineItems } from "./mockData";

const TODAY = dayOf(2026, 12, 23);

describe("demo dates", () => {
  it("round-trips calendar days", () => {
    expect(ymdOf(dayOf(2026, 2, 28))).toEqual([2026, 2, 28]);
    expect(dayOf(2026, 3, 1) - dayOf(2026, 2, 28)).toBe(1);
  });

  it("takes today in Bangkok, not UTC", () => {
    // 2026-12-23 18:30 UTC is already 2026-12-24 01:30 in Bangkok
    expect(bangkokToday(new Date("2026-12-23T18:30:00Z"))).toBe(dayOf(2026, 12, 24));
    expect(bangkokToday(new Date("2026-12-23T16:59:00Z"))).toBe(dayOf(2026, 12, 23));
  });
});

describe("mock data (FR-SYS-202)", () => {
  const docs = generateDemoDocs(TODAY);

  it("is the same for the same day (AC-FR-SYS-202-02)", () => {
    const again = generateDemoDocs(TODAY);
    expect(again).toBe(docs); // cached for the day
    const fresh = generateDemoDocs(TODAY, { cache: false });
    expect(fresh).toEqual(docs);
  });

  it("covers the 24 months before today and nothing after it", () => {
    expect(dataStart(TODAY)).toBe(dayOf(2024, 12, 1));
    expect(docs[0]!.day).toBeGreaterThanOrEqual(dayOf(2024, 12, 1));
    expect(docs[0]!.day).toBeLessThan(dayOf(2024, 12, 8));
    expect(docs[docs.length - 1]!.day).toBeLessThanOrEqual(TODAY);
    const months = new Set(docs.map((d) => ymdOf(d.day).slice(0, 2).join("-")));
    expect(months.size).toBe(25); // Dec 2024 … Dec 2026 (to date)
  });

  it("is sorted by day with unique, per-type increasing document numbers", () => {
    for (let i = 1; i < docs.length; i++) expect(docs[i]!.day).toBeGreaterThanOrEqual(docs[i - 1]!.day);
    expect(new Set(docs.map((d) => d.no)).size).toBe(docs.length);
    expect(new Set(docs.map((d) => d.id)).size).toBe(docs.length);
    const nov = docs.filter((d) => d.type === "INV" && d.no.startsWith("INV-2611-"));
    expect(nov[0]!.no).toBe("INV-2611-00001");
    expect(nov.map((d) => d.no)).toEqual([...nov.map((d) => d.no)].sort());
  });

  it("keeps the business shape: categories, parties, PO and payment states", () => {
    for (const d of docs) {
      expect(d.amount).toBeGreaterThan(0);
      // two decimals at most
      expect(Math.abs(d.amount * 100 - Math.round(d.amount * 100))).toBeLessThan(1e-6);
      expect(d.taxId).toMatch(/^\d{13}$/);
      if (d.cat === "OTH") expect(d.prod).toBeUndefined();
      else expect(d.prod).toBeDefined();
      expect(d.poStatus !== undefined).toBe(d.cat === "EXP" && d.type === "PO");
      expect(d.paidDay !== undefined).toBe(d.cat === "SAL" && d.type === "INV");
      if (d.exported) expect(d.status).toBe("COMPLETED");
    }
    // a supplier only on the expense side, a customer only on the sales side
    const expParties = new Set(docs.filter((d) => d.cat === "EXP").map((d) => d.party));
    const salParties = new Set(docs.filter((d) => d.cat === "SAL").map((d) => d.party));
    expect([...expParties].some((p) => salParties.has(p))).toBe(false);
  });

  it("is about the prototype's scale in November 2026", () => {
    const nov = docs.filter((d) => d.day >= dayOf(2026, 11, 1) && d.day <= dayOf(2026, 11, 30));
    expect(nov.length).toBeGreaterThan(2200);
    expect(nov.length).toBeLessThan(2900);
    const net = (cat: string) => nov.filter((d) => d.cat === cat && (d.type === "INV" || d.type === "CN"))
      .reduce((s, d) => s + (d.type === "CN" ? -d.amount : d.amount), 0);
    expect(net("EXP")).toBeGreaterThan(11e6);
    expect(net("EXP")).toBeLessThan(15e6);
    expect(net("SAL")).toBeGreaterThan(17e6);
    expect(net("SAL")).toBeLessThan(23e6);
  });

  it("only very recent documents are still processing or in review", () => {
    const old = docs.filter((d) => d.day < TODAY - 7);
    expect(old.filter((d) => d.status === "PROCESSING")).toEqual([]);
    expect(docs.filter((d) => d.day >= TODAY - 2).some((d) => d.status !== "COMPLETED")).toBe(true);
  });

  it("generates fast enough for a page load", () => {
    const t0 = performance.now();
    generateDemoDocs(dayOf(2026, 6, 1), { cache: false });
    expect(performance.now() - t0).toBeLessThan(500);
  });
});

describe("line items (FR-SYS-209 data)", () => {
  const docs = generateDemoDocs(TODAY);

  it("add up exactly: items = subtotal, subtotal + VAT 7% = amount (AC-FR-SYS-209-01)", () => {
    for (const d of docs.filter((_, i) => i % 37 === 0)) {
      const li = lineItems(d);
      const cents = (v: number) => Math.round(v * 100);
      expect(li.items.length).toBeGreaterThan(0);
      expect(li.items.reduce((s, i) => s + cents(i.total), 0)).toBe(cents(li.subtotal));
      for (const i of li.items) expect(cents(i.unitPrice) * i.qty).toBe(cents(i.total));
      expect(cents(li.subtotal) + cents(li.vat)).toBe(cents(d.amount));
      expect(Math.abs(li.vat - li.subtotal * 0.07)).toBeLessThan(0.02 + li.items.length * 0.01);
    }
  });

  it("is the same every time for one document", () => {
    const d = docs[100]!;
    expect(lineItems(d)).toEqual(lineItems(d));
  });

  it("matches a ฿580,000.00 invoice exactly", () => {
    const d = { ...docs.find((x) => x.type === "INV")!, amount: 580000 };
    const li = lineItems(d);
    expect(li.subtotal).toBe(542056.07);
    expect(li.vat).toBe(37943.93);
  });
});
