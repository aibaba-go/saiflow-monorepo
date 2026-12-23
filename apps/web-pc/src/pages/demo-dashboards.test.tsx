import { act, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { transactionRows } from "../demo-dashboards/aggregate";
import { dayOf } from "../demo-dashboards/dates";
import { formatBaht } from "../demo-dashboards/format";
import { overviewInsights } from "../demo-dashboards/insights";
import { dataStart, generateDemoDocs } from "../demo-dashboards/mockData";
import { resolvePeriod } from "../demo-dashboards/period";
import { useDemoDashboard } from "../demo-dashboards/store";
import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn, userEvent } from "../test/app";
import { ORG, PERSONAL } from "../test/fixtures";

// 2026-12-23 in Bangkok: the default period is November 2026
const NOW = new Date("2026-12-23T05:00:00Z");
const TODAY = dayOf(2026, 12, 23);
const START = dataStart(TODAY);
const DOCS = generateDemoDocs(TODAY);
const NOV = resolvePeriod({ kind: "month", year: 2026, month: 11 }, TODAY, START);

beforeEach(() => {
  vi.useFakeTimers({ toFake: ["Date"], now: NOW });
  vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
  localStorage.clear();
  sessionStorage.clear();
  useTenantChoice.getState().reset();
  useLanguage.getState().setLang("en");
  useDemoDashboard.getState().reset();
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
});

const kpi = (label: string) => screen.getByRole("region", { name: label }).querySelector(".pc-demo-kpi__value")!.textContent;
const tableRows = () => (within(screen.getByTestId("demo-transactions")).getAllByRole("row") as HTMLTableRowElement[]).slice(1).filter((r) => !r.classList.contains("ant-table-placeholder"));
const showing = () => screen.getByText(/^Showing \S+ of \S+$/).textContent;

describe("demo dashboards: data and marking (FR-SYS-202)", () => {
  it("marks the page as demo data and explains the figures (AC-FR-SYS-202-02)", async () => {
    signedIn();
    renderAt("/dashboard/expense");
    expect(await screen.findByTestId("page-demo-expense")).toBeInTheDocument();
    expect(screen.getByText(en("demo.badge"))).toBeInTheDocument();
    expect(screen.getByText(en("demo.footer"))).toBeInTheDocument();
    expect(screen.getByTestId("demo-range")).toHaveTextContent("Nov 1, 2026 – Nov 30, 2026");
  });

  it("shows the same figures after switching language and back (AC-FR-SYS-202-02)", async () => {
    signedIn();
    renderAt("/dashboard/expense");
    await screen.findByTestId("page-demo-expense");
    const amount = kpi(en("demo.kpi.totalExpense"));
    const orders = kpi(en("demo.kpi.purchaseOrders"));
    const expected = transactionRows(DOCS, "EXP", NOV, "ALL", "ALL", {})
      .filter((d) => d.type === "INV" || d.type === "CN").reduce((s, d) => s + (d.type === "CN" ? -d.amount : d.amount), 0);
    expect(amount).toBe(formatBaht(expected));
    act(() => useLanguage.getState().setLang("th"));
    expect((await screen.findAllByText("30 พ.ย. 2026", { exact: false })).length).toBeGreaterThan(0);
    act(() => useLanguage.getState().setLang("en"));
    await screen.findByText(en("demo.kpi.totalExpense"));
    expect(kpi(en("demo.kpi.totalExpense"))).toBe(amount);
    expect(kpi(en("demo.kpi.purchaseOrders"))).toBe(orders);
  });

  it("does not read tenant data, and switching tenant changes nothing (AC-FR-SYS-202-01)", async () => {
    localStorage.setItem("saiflow.pc.tenant.7", "5");
    useTenantChoice.getState().reset();
    const api = signedIn({}, { tenants: [PERSONAL, ORG] });
    renderAt("/dashboard");
    await screen.findByTestId("page-demo-overview");
    const before = kpi(en("demo.kpi.totalDocs"));
    await userEvent.click(await screen.findByRole("button", { name: en("tenant.switch") }));
    await userEvent.click(await screen.findByRole("menuitem", { name: en("tenant.personal") }));
    // the personal account is the default choice: its stored id is cleared
    await waitFor(() => expect(localStorage.getItem("saiflow.pc.tenant.7")).toBeNull());
    expect(kpi(en("demo.kpi.totalDocs"))).toBe(before);
    const paths = api.calls.map((r) => new URL(r.url).pathname);
    expect(paths.filter((p) => /ocr|jobs|documents|files|reports|dashboard|library|exports/.test(p))).toEqual([]);
  });
});

describe("overview (FR-SYS-203)", () => {
  it("counts the period and switches the business and top tabs (AC-FR-SYS-203-02)", async () => {
    signedIn();
    renderAt("/dashboard");
    await screen.findByTestId("page-demo-overview");
    const nov = DOCS.filter((d) => d.day >= NOV.from && d.day <= NOV.to).length;
    expect(kpi(en("demo.kpi.totalDocs"))).toBe(nov.toLocaleString("en-US"));
    const business = screen.getByRole("tablist", { name: en("demo.business.title") });
    await userEvent.click(within(business).getByRole("tab", { name: en("demo.cat.EXP") }));
    const tiles = screen.getAllByTestId("demo-tile").map((t) => t.getAttribute("data-tile"));
    expect(tiles).toEqual(["PO", "GRN", "INV", "RCPT"]);
    const top = screen.getByRole("tablist", { name: en("demo.top.title") });
    await userEvent.click(within(top).getByRole("tab", { name: en("demo.top.suppliers") }));
    expect(within(screen.getByRole("list", { name: en("demo.top.suppliers") })).getAllByRole("button")).toHaveLength(3);
    const statuses = within(screen.getByTestId("demo-recent")).getAllByRole("row").slice(1).map((r) => r.querySelector("[data-status]")!.getAttribute("data-status"));
    expect(statuses).toHaveLength(5);
    for (const s of statuses) expect(["COMPLETED", "PROCESSING", "REVIEW"]).toContain(s);
  });
});

describe("cross filtering and jumps (FR-SYS-207, FR-SYS-208)", () => {
  it("filters by type, then supplier, then removes the type (AC-FR-SYS-208-01)", async () => {
    signedIn();
    renderAt("/dashboard/expense");
    await screen.findByTestId("page-demo-expense");
    await userEvent.click(screen.getByRole("button", { name: /^Raw material/ }));
    for (const r of tableRows()) expect(["Invoice", "Credit note"]).toContain(r.cells[1]!.textContent);
    const topSupplier = within(screen.getByRole("list", { name: en("demo.top5.suppliers") })).getAllByRole("button")[0]!;
    const name = topSupplier.querySelector(".pc-demo-bars__name")!.textContent!;
    await userEvent.click(topSupplier);
    const both = transactionRows(DOCS, "EXP", NOV, "ALL", "ALL", { prod: "RAW", party: name });
    expect(showing()).toBe(`Showing ${Math.min(8, both.length)} of ${both.length}`);
    for (const r of tableRows()) expect(r.cells[2]!.textContent).toBe(name);
    await userEvent.click(screen.getByRole("button", { name: en("demo.filters.remove", { name: "Raw material" }) }));
    const party = transactionRows(DOCS, "EXP", NOV, "ALL", "ALL", { party: name });
    expect(showing()).toBe(`Showing 8 of ${party.length.toLocaleString("en-US")}`);
    expect(screen.queryByRole("button", { name: en("demo.filters.remove", { name: "Raw material" }) })).not.toBeInTheDocument();
  });

  it("the overview's late-payment insight opens the sales invoices it counts (AC-FR-SYS-208-02)", async () => {
    signedIn();
    renderAt("/dashboard");
    await screen.findByTestId("page-demo-overview");
    const n = overviewInsights({ docs: DOCS, period: NOV, site: "ALL", start: START, today: TODAY })[1]!.vars.n!;
    await userEvent.click(screen.getByRole("button", { name: new RegExp(`^${n} invoices at risk`) }));
    expect(await screen.findByTestId("page-demo-sales")).toBeInTheDocument();
    expect(within(screen.getByRole("tablist", { name: en("demo.tx.recent") })).getByRole("tab", { name: en("demo.type.INV") })).toHaveAttribute("aria-selected", "true");
    expect(showing()).toBe(`Showing ${Math.min(8, n)} of ${n}`);
    expect(screen.getByRole("button", { name: en("demo.filters.remove", { name: en("demo.ar.outstanding") + ": " + en("demo.aging.GT60") }) })).toBeInTheDocument();
  });

  it("a month picked on the trend becomes the period of all pages (AC-FR-SYS-208-03)", async () => {
    signedIn();
    renderAt("/dashboard/sales");
    await screen.findByTestId("page-demo-sales");
    await userEvent.click(screen.getByRole("button", { name: "Sep" }));
    expect(screen.getByTestId("demo-range")).toHaveTextContent("Sep 1, 2026 – Sep 30, 2026");
    await userEvent.click(within(screen.getByRole("menu")).getByText(en("nav.demoOverview")));
    expect(await screen.findByTestId("page-demo-overview")).toBeInTheDocument();
    expect(screen.getByTestId("demo-range")).toHaveTextContent("Sep 1, 2026 – Sep 30, 2026");
  });

  it("a site chosen on one page holds on the others (AC-FR-SYS-207-02)", async () => {
    signedIn();
    renderAt("/dashboard/expense");
    await screen.findByTestId("page-demo-expense");
    await userEvent.click(screen.getByRole("combobox", { name: en("demo.site.label") }));
    const opts = await screen.findAllByTitle(en("demo.site.RYG"));
    await userEvent.click(opts[opts.length - 1]!);
    const ryg = DOCS.filter((d) => d.day >= NOV.from && d.day <= NOV.to && d.site === "RYG").length;
    await userEvent.click(within(screen.getByRole("menu")).getByText(en("nav.demoOverview")));
    await screen.findByTestId("page-demo-overview");
    expect(kpi(en("demo.kpi.totalDocs"))).toBe(ryg.toLocaleString("en-US"));
  });
});

describe("sales (FR-SYS-205)", () => {
  it("the invoice tab lists sales invoices with their payment state (AC-FR-SYS-204-02)", async () => {
    signedIn();
    renderAt("/dashboard/sales");
    await screen.findByTestId("page-demo-sales");
    await userEvent.click(within(screen.getByRole("tablist", { name: en("demo.tx.recent") })).getByRole("tab", { name: en("demo.type.INV") }));
    expect(screen.getByRole("columnheader", { name: en("demo.col.customer") })).toBeInTheDocument();
    for (const r of tableRows()) {
      expect(r.cells[1]!.textContent).toBe("Invoice");
      expect(["PAID", "UNPAID", "LATE"]).toContain(r.querySelector("[data-status]")!.getAttribute("data-status"));
    }
  });

  it("a recommendation stays ticked after a reload (AC-FR-SYS-206-02)", async () => {
    signedIn();
    const { unmount } = renderAt("/dashboard/sales");
    await screen.findByTestId("page-demo-sales");
    const rec = () => screen.getByRole("button", { name: en("demo.rec.s2") });
    await userEvent.click(rec());
    unmount();
    useDemoDashboard.getState().reset();
    renderAt("/dashboard/sales");
    await screen.findByTestId("page-demo-sales");
    expect(rec()).toHaveAttribute("aria-pressed", "true");
  });
});
