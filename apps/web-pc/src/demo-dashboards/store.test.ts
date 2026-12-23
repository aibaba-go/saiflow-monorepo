import { beforeEach, describe, expect, it } from "vitest";

import { PAGE_SIZE, MORE_ROWS, RECS_KEY, useDemoDashboard } from "./store";

const s = () => useDemoDashboard.getState();

beforeEach(() => {
  localStorage.clear();
  s().reset();
});

describe("demo dashboard state (FR-SYS-206–208)", () => {
  it("starts on the default period, all sites, all tabs, no filters, 8 rows", () => {
    expect(s().preset).toBeNull();
    expect(s().site).toBe("ALL");
    expect(s().expense).toEqual({ tab: "ALL", filters: {}, limit: PAGE_SIZE });
    expect(s().sales).toEqual({ tab: "ALL", filters: {}, limit: PAGE_SIZE });
    expect(s().overview).toEqual({ businessTab: "ALL", topTab: "CUS", highlight: null });
    expect(PAGE_SIZE).toBe(8);
    expect(MORE_ROWS).toBe(10);
  });

  it("shows 10 more rows each time and back to 8 on a new tab, period or site (AC-FR-SYS-206-01)", () => {
    s().showMore("expense");
    expect(s().expense.limit).toBe(18);
    s().setTab("expense", "PO");
    expect(s().expense).toMatchObject({ tab: "PO", limit: 8 });
    s().showMore("expense");
    s().showMore("sales");
    s().setPreset({ kind: "month", year: 2026, month: 9 });
    expect([s().expense.limit, s().sales.limit]).toEqual([8, 8]);
    s().showMore("sales");
    s().setSite("RYG");
    expect(s().sales.limit).toBe(8);
  });

  it("keeps period and site for all three pages (AC-FR-SYS-207-02)", () => {
    s().setPreset({ kind: "ytd" });
    s().setSite("CBI");
    expect([s().preset, s().site]).toEqual([{ kind: "ytd" }, "CBI"]);
  });

  it("toggles filters; a second click on the same value removes it (AC-FR-SYS-208-01)", () => {
    s().toggleFilter("expense", "prod", "RAW");
    s().toggleFilter("expense", "party", "A");
    expect(s().expense.filters).toEqual({ prod: "RAW", party: "A" });
    s().toggleFilter("expense", "prod", "RAW");
    expect(s().expense.filters).toEqual({ party: "A" });
    s().toggleFilter("expense", "prod", "SPARE");
    s().removeFilter("expense", "party");
    expect(s().expense.filters).toEqual({ prod: "SPARE" });
    s().clearFilters("expense");
    expect(s().expense).toMatchObject({ tab: "ALL", filters: {} });
  });

  it("a status filter opens the PO tab, an age filter the invoice tab", () => {
    s().toggleFilter("expense", "po", "OVERDUE");
    expect(s().expense).toMatchObject({ tab: "PO", filters: { po: "OVERDUE" } });
    s().toggleFilter("sales", "aging", "A1");
    expect(s().sales).toMatchObject({ tab: "INV", filters: { aging: "A1" } });
  });

  it("a target replaces the page's tab and filters and may switch the period (AC-FR-SYS-208-02)", () => {
    s().toggleFilter("sales", "party", "X");
    s().showMore("sales");
    s().applyTarget({ view: "sales", tab: "INV", filters: { aging: "GT60" } });
    expect(s().sales).toEqual({ tab: "INV", filters: { aging: "GT60" }, limit: 8 });
    s().applyTarget({ view: "expense", tab: "PO", filters: { po: "OVERDUE" }, period: { kind: "last3" } });
    expect(s().preset).toEqual({ kind: "last3" });
    s().applyTarget({ view: "overview", highlight: "exported" });
    expect(s().overview).toMatchObject({ businessTab: "ALL", highlight: "exported" });
    s().setOverviewTab("businessTab", "SAL");
    expect(s().overview.highlight).toBeNull();
  });

  it("marks exported documents", () => {
    s().markExported([3, 5]);
    s().markExported([5, 8]);
    expect([...s().exportedIds].sort()).toEqual([3, 5, 8]);
  });
});

describe("recommendation ticks (AC-FR-SYS-206-02)", () => {
  it("are kept in this browser", () => {
    s().toggleRec("e1");
    expect(s().recs).toEqual({ e1: true });
    expect(JSON.parse(localStorage.getItem(RECS_KEY)!)).toEqual({ e1: true });
    s().reset(); // a page reload
    expect(s().recs).toEqual({ e1: true });
    s().toggleRec("e1");
    expect(s().recs).toEqual({});
  });

  it("still work when the storage is unreadable", () => {
    localStorage.setItem(RECS_KEY, "{not json");
    s().reset();
    expect(s().recs).toEqual({});
    s().toggleRec("s2");
    expect(s().recs).toEqual({ s2: true });
  });
});
