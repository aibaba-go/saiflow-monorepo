/** The invoice and receipt dashboards (FR-REPORT-024, 030, 033..039, 044; FR-SYS-211). */
import { configure, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { Expense, Overview, Row, Rows, Sales } from "../dashboards/api";
import { useDashboards } from "../dashboards/store";
import { selected } from "../layout/AppLayout";
import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn, userEvent } from "../test/app";
import { ORG, PERSONAL, type UsableTenant } from "../test/fixtures";
import { json, type MockApi } from "../test/mockApi";

const D = "/api/v1/business-dashboards";
const compared = { from: "2026-10-01", to: "2026-10-31", value: "100000.00", change_pct: "10.0" };
const none = { from: "2025-11-01", to: "2025-11-30", value: null, change_pct: null };
const figure = (value: string) => ({ value, previous: compared, year_before: none });
const BUCKETS = ["not_due", "d1_30", "d31_60", "d61_90", "d90_plus", "no_due_date"] as const;
const owed = {
  amount: "1916300.72",
  documents: 2,
  aging: BUCKETS.map((bucket) =>
    bucket === "not_due" ? { bucket, amount: "1699618.12", documents: 1 }
    : bucket === "d1_30" ? { bucket, amount: "216682.60", documents: 1 }
    : { bucket, amount: "0.00", documents: 0 }),
};
const months = (values: Record<number, string>) => Array.from({ length: 12 }, (_, i) => values[i + 1] ?? null);
const trend = { year: 2026, values: months({ 10: "100000.00", 11: "-30000.00" }), previous: null };
const range = { from: "2026-11-01", to: "2026-11-30", cutoff: "2026-11-30" };
const rank = (counterparty: string, name: string, amount: string) => ({ counterparty, name, amount, documents: 1, share_pct: "40.0" });

const overview: Overview = {
  ...range, sales: figure("100000.00"), expense: figure("130000.00"), balance: figure("-30000.00"),
  receivable: { ...owed, amount: "5.00" }, payable: owed, vat_output: "14000.00", vat_input: "5997.52", vat_net: "8002.48",
  trend, top_customers: [rank("3", "Customer K", "100000.00")], top_suppliers: [rank("4", "Supplier S", "130000.00")],
  invoices: 2, receipts: 1,
  latest: [{ job_id: "j-9", doc_type: "RECEIPT", direction: "UNKNOWN", doc_no: "RC-9", doc_date: "2026-11-20", counterparty_name: null, total_amount: "1070.00", official_at: "2026-11-21T00:00:00Z" }],
};
const row = (over: Partial<Row> = {}): Row => ({
  job_id: "j-1", scan_job_ids: ["j-1"], doc_type: "INVOICE", direction: "EXPENSE", doc_no: "IV-1", doc_date: "2026-11-02",
  counterparty: "4", counterparty_name: "Supplier S", tax_id: "0105500000002", tax_id_from_directory: false, salesman: null,
  due_date: "2026-12-17", due_source: "PRINTED", payment_date: null, paid_at_issue: false, base: "202507.10", discount: "0.00",
  vat: "14175.50", total: "216682.60", paid: "0.00", unpaid: "216682.60", status: "UNPAID", owed_at_cutoff: "216682.60", can_edit: true, ...over,
});
const side = {
  ...range, amount: figure("130000.00"), documents: 2, previous_documents: 1, trend, ranking: [rank("4", "Supplier S", "130000.00")],
  top1_share_pct: "60.0", top3_share_pct: "100.0", discount: "1748.55", vat: "5997.52", owed, duplicate_groups: 1, duplicate_scans: 2,
};
const expense: Expense = { ...side, discount_ranking: [rank("4", "Supplier S", "1748.55")], due_soon: [row({ doc_no: "SOON-1" })] };
const sales: Sales = {
  ...side, ranking: [rank("3", "Customer K", "100000.00")],
  salesmen: [{ salesman: "Mana", amount: "80000.00", documents: 1 }, { salesman: null, amount: "20000.00", documents: 1 }],
  overdue: [rank("3", "Customer K", "40000.00")],
};
const rows = (items: Row[], documents = items.length): Rows => ({
  cutoff: "2026-11-30", page: 1, page_size: 10, items,
  totals: { documents, base: "202507.10", discount: "0.00", vat: "14175.50", total: "216682.60", paid: "0.00", unpaid: "216682.60", owed_at_cutoff: "216682.60" },
});
const usage = (code: string) => ({
  plan: { code, name: code }, source: "admin", ends_at: null, quota: null, used: 0, remaining: null, member_limit: null,
  active: true, reminder: null, free_remaining: 0, free_expires_at: null, free_paused: false,
});
const org = { tenant_id: 5, name: "Siam Tools", contact_phone: "0", address: null, status: "active", verification_status: "none", member_count: 1, created_at: "2026-01-01T00:00:00Z", member_limit: null, seats_used: 1, tax_id: "0105500000001", tax_id_verified: false };

const OWNER: UsableTenant = { ...ORG, is_owner: true, role: null, permissions: [] };
const VIEWER: UsableTenant = { ...ORG, permissions: ["report_view"] };

function setup(tenant: UsableTenant = OWNER, routes: Parameters<typeof signedIn>[0] = {}, plan = "starter", others: UsableTenant[] = []): MockApi {
  localStorage.setItem("saiflow.pc.tenant.7", String(tenant.tenant_id));
  return signedIn(
    {
      "GET /api/v1/billing/usage": () => json(200, usage(plan)),
      "GET /api/v1/organizations/5": () => json(200, org),
      "GET /api/v1/organizations/6": () => json(200, { ...org, tenant_id: 6 }),
      [`GET ${D}/attention`]: () => json(200, { count: 0, groups: [] }),
      [`GET ${D}/overview`]: () => json(200, overview),
      [`GET ${D}/expense`]: () => json(200, expense),
      [`GET ${D}/sales`]: () => json(200, sales),
      [`GET ${D}/overview/documents`]: () => json(200, rows([row()])),
      [`GET ${D}/expense/documents`]: () => json(200, rows([row()])),
      [`GET ${D}/sales/documents`]: () => json(200, rows([row({ direction: "SALES", counterparty_name: "Customer K" })])),
      ...routes,
    },
    { tenants: [PERSONAL, tenant, ...others] },
  );
}
/** The query of the latest call to a path. */
const lastQuery = (api: MockApi, path: string) => {
  const found = api.calls.map((c) => new URL(c.url)).filter((u) => u.pathname === path);
  return Object.fromEntries(found[found.length - 1]!.searchParams);
};
const region = (name: string) => screen.findByRole("region", { name });
const menuLabels = async () => within(await screen.findByRole("menu")).getAllByRole("link").map((a) => a.getAttribute("aria-label"));

// The pages load as their own chunk and render slowly in jsdom, much slower while every
// package's tests run at once: load them before the first test and wait longer.
vi.setConfig({ testTimeout: 60_000, hookTimeout: 60_000 });
beforeAll(async () => {
  configure({ asyncUtilTimeout: 20_000 });
  await import("./DashboardPages");
});

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  useTenantChoice.getState().reset();
  useDashboards.getState().reset();
  useLanguage.getState().setLang("en");
});

describe("who sees the dashboards (AC-FR-REPORT-024-01, 02)", () => {
  it("shows the three entries right after Home to a report viewer", async () => {
    setup(VIEWER);
    renderAt("/dashboard/sales");
    expect(await screen.findByTestId("page-dashboard-sales")).toBeInTheDocument();
    const labels = await menuLabels();
    const home = labels.indexOf(en("nav.home"));
    expect(labels.slice(home + 1, home + 4)).toEqual([en("nav.overview"), en("nav.expense"), en("nav.sales")]);
    expect([selected("/dashboard"), selected("/dashboard/expense"), selected("/dashboard/sales")]).toEqual(["overview", "expense", "sales"]);
  });

  it.each([
    ["a member without report_view", { ...ORG, permissions: ["data_browse", "export"] }, "starter"],
    ["an organization on the free plan", OWNER, "kinder"],
  ])("%s: no entries, and the address does not exist", async (_, tenant, plan) => {
    const api = setup(tenant, {}, plan);
    renderAt("/dashboard/expense");
    expect(await screen.findByText(en("common.notFound"))).toBeInTheDocument();
    expect(await menuLabels()).not.toContain(en("nav.expense"));
    expect(api.count(`GET ${D}/expense`)).toBe(0);
  });
});

describe("overview (FR-REPORT-034)", () => {
  it("shows the figures exactly as the server sent them", async () => {
    setup();
    renderAt("/dashboard");
    const balance = await region(en("dash.balance"));
    expect(balance).toHaveTextContent("−฿30,000.00");
    expect(balance).toHaveTextContent("+10.0%");
    expect(balance).toHaveTextContent(en("dash.noComparison")); // the year before
    expect(await region(en("dash.payable"))).toHaveTextContent("฿1,916,300.72");
    expect(await region(en("dash.vat"))).toHaveTextContent("฿8,002.48");
    expect(screen.getByText(en("dash.note.balance"))).toBeInTheDocument();
    expect(screen.getByText(en("dash.note.credit"))).toBeInTheDocument();
    expect(screen.getAllByText(en("dash.note.owed"))).toHaveLength(2);
  });

  it("draws no point for a month without documents (AC-FR-REPORT-034-01)", async () => {
    setup();
    renderAt("/dashboard");
    const panel = await region(en("dash.balanceTrend"));
    expect([...panel.querySelectorAll("[data-point]")].map((c) => c.getAttribute("data-point"))).toEqual(["9", "10"]);
    expect(panel.querySelectorAll("[data-series]")).toHaveLength(1); // no line for last year
    expect(within(panel).getAllByRole("button")).toHaveLength(2);
    expect(within(panel).getByRole("button", { name: "Nov 2026: −฿30,000.00" })).toBeInTheDocument();
  });

  it("a month lists its documents; an age opens the payable list", async () => {
    const api = setup();
    renderAt("/dashboard");
    await userEvent.click(await screen.findByRole("button", { name: /^Nov 2026:/ }));
    expect(await screen.findByTestId("dash-documents")).toHaveTextContent(en("dash.direction.EXPENSE"));
    expect(lastQuery(api, `${D}/overview/documents`)).toMatchObject({ month: "2026-11" });
    const payable = await region(en("dash.payable"));
    await userEvent.click(within(payable).getByRole("button", { name: new RegExp(`^${en("dash.aging.d1_30")}`) }));
    expect(await screen.findByTestId("page-dashboard-expense")).toBeInTheDocument();
    await waitFor(() => expect(lastQuery(api, `${D}/expense/documents`)).toMatchObject({ aging: "d1_30" }));
  });
});

describe("expense and sales (FR-REPORT-035, 036, 038)", () => {
  it("lists exactly the clicked figure and goes back", async () => {
    const api = setup();
    renderAt("/dashboard/expense");
    const aging = await region(en("dash.payableAging"));
    await userEvent.click(within(aging).getByRole("button", { name: new RegExp(`^${en("dash.aging.d1_30")}`) }));
    const list = await screen.findByTestId("dash-documents");
    await waitFor(() => expect(lastQuery(api, `${D}/expense/documents`)).toMatchObject({ aging: "d1_30", page: "1" }));
    // the amount as of the cut-off date is shown next to today's
    expect(await within(list).findAllByText(en("dash.col.owedOn", { date: "Nov 30, 2026" }))).not.toHaveLength(0);
    // another figure replaces it, so the total is that figure
    const top = await region(en("dash.topSuppliers", { n: 5 }));
    await userEvent.click(within(top).getByRole("button", { name: /Supplier S/ }));
    await waitFor(() => expect(lastQuery(api, `${D}/expense/documents`)).toMatchObject({ counterparty: "4" }));
    expect(lastQuery(api, `${D}/expense/documents`)).not.toHaveProperty("aging");
    await userEvent.click(within(list).getByRole("button", { name: en("dash.removeFilter", { name: "Supplier S" }) }));
    await waitFor(() => expect(lastQuery(api, `${D}/expense/documents`)).not.toHaveProperty("counterparty"));
  });

  it("due soon, duplicates and scans of the same paper", async () => {
    const api = setup(OWNER, {
      [`GET ${D}/expense/documents`]: () => json(200, rows([row({ scan_job_ids: ["j-1", "j-2"] })])),
    });
    renderAt("/dashboard/expense");
    expect(await region(en("dash.dueSoon"))).toHaveTextContent("SOON-1");
    const note = await screen.findByText(new RegExp("scanned more than once \\(2 scans\\)"));
    await userEvent.click(within(note).getByRole("button", { name: en("dash.showList") }));
    await waitFor(() => expect(lastQuery(api, `${D}/expense/documents`)).toMatchObject({ duplicates: "true" }));
    expect(await screen.findByRole("link", { name: `IV-1 ${en("dash.scan", { n: 2 })}` })).toHaveAttribute("href", "/documents/j-2");
  });

  it("the two date columns are named for the side (AC-FR-REPORT-044-01)", async () => {
    setup(OWNER, {
      [`GET ${D}/expense/documents`]: () => json(200, rows([
        row({ doc_no: "CREDIT", due_source: "DERIVED" }),
        row({ job_id: "j-2", doc_no: "CASH", due_date: null, due_source: "NONE", payment_date: "2026-11-25", paid_at_issue: true, status: "PAID", unpaid: "0.00" }),
      ])),
    });
    const { unmount } = renderAt("/dashboard/expense");
    const list = await screen.findByTestId("dash-documents");
    const cash = (await within(list).findByText("CASH")).closest("tr")!;
    expect(within(cash).getAllByRole("cell").slice(4, 6).map((c) => c.textContent)).toEqual(["–", "Nov 25, 2026"]);
    const credit = within(list).getByText("CREDIT").closest("tr")!;
    expect(within(credit).getAllByRole("cell").slice(4, 6).map((c) => c.textContent)).toEqual([`Dec 17, 2026${en("dash.derived")}`, "–"]);
    expect(within(list).getByRole("columnheader", { name: "Payment Due Date" })).toBeInTheDocument();
    expect(within(list).getByRole("columnheader", { name: "Payment Date" })).toBeInTheDocument();
    unmount();
    renderAt("/dashboard/sales");
    expect(await within(await screen.findByTestId("dash-documents")).findByRole("columnheader", { name: "Payment Received Date" })).toBeInTheDocument();
  });

  it("sales without a salesperson can be listed (AC-FR-REPORT-036-01)", async () => {
    const api = setup();
    renderAt("/dashboard/sales");
    const panel = await region(en("dash.bySalesman"));
    await userEvent.click(within(panel).getByRole("button", { name: new RegExp(en("dash.notStated")) }));
    await waitFor(() => expect(lastQuery(api, `${D}/sales/documents`)).toHaveProperty("salesman", ""));
    const late = await region(en("dash.overdueCustomers"));
    await userEvent.click(within(late).getByRole("button", { name: /Customer K/ }));
    await waitFor(() => expect(lastQuery(api, `${D}/sales/documents`)).toMatchObject({ overdue: "true", counterparty: "3" }));
  });

  it("the period stays when changing the page (AC-FR-REPORT-037-02)", async () => {
    const api = setup();
    useDashboards.getState().setPreset({ kind: "custom", from: "2026-08-05", to: "2026-08-20" });
    renderAt("/dashboard/expense");
    await screen.findByTestId("dash-documents");
    expect(lastQuery(api, `${D}/expense`)).toEqual({ from: "2026-08-05", to: "2026-08-20", compare: "custom" });
    await userEvent.click(within(screen.getByRole("menu")).getByRole("link", { name: en("nav.sales") }));
    expect(await screen.findByTestId("page-dashboard-sales")).toBeInTheDocument();
    await waitFor(() => expect(lastQuery(api, `${D}/sales`)).toEqual({ from: "2026-08-05", to: "2026-08-20", compare: "custom" }));
    expect(screen.getByTestId("dash-range")).toHaveTextContent("Aug 5, 2026 – Aug 20, 2026");
  });
});

describe("export (AC-FR-REPORT-039-01, 02)", () => {
  it("asks for the list on screen in the interface language", async () => {
    URL.createObjectURL = () => "blob:x";
    URL.revokeObjectURL = () => {};
    const api = setup(OWNER, { [`GET ${D}/expense/export`]: () => new Response("x", { status: 200 }) });
    renderAt("/dashboard/expense");
    const top = await region(en("dash.topSuppliers", { n: 5 }));
    await userEvent.click(within(top).getByRole("button", { name: /Supplier S/ }));
    const button = await screen.findByRole("button", { name: new RegExp(en("dash.export")) });
    await waitFor(() => expect(button).toBeEnabled());
    await userEvent.click(button);
    await waitFor(() => expect(lastQuery(api, `${D}/expense/export`)).toMatchObject({ counterparty: "4", language: "en" }));
  });

  it("no button without the right to export", async () => {
    setup(VIEWER);
    renderAt("/dashboard/expense");
    expect(await screen.findByText("IV-1")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: new RegExp(en("dash.export")) })).not.toBeInTheDocument();
  });
});

describe("missing tax ID, errors and tenant switch", () => {
  it.each([[OWNER, true], [VIEWER, false]])("asks for the tax ID; only the owner gets the link (AC-FR-SYS-211-01)", async (tenant, link) => {
    setup(tenant, { "GET /api/v1/organizations/5": () => json(200, { ...org, tax_id: null }) });
    renderAt("/dashboard");
    expect(await screen.findByText(en("dash.noTaxId"))).toBeInTheDocument();
    expect(!!screen.queryByRole("link", { name: en("dash.addTaxId") })).toBe(link);
  });

  it("a failed page can be loaded again", async () => {
    let fail = true;
    setup(OWNER, { [`GET ${D}/expense`]: () => (fail ? json(503, { code: "query_timeout", message_key: "x" }) : json(200, expense)) });
    renderAt("/dashboard/expense");
    expect(await screen.findByText(en("err.query_timeout"))).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: en("common.retry") }));
    expect(await region(en("dash.expense"))).toHaveTextContent("฿130,000.00");
  });

  it("nothing of the other organization stays after a switch (AC-FR-REPORT-024-03)", async () => {
    const second: UsableTenant = { ...OWNER, tenant_id: 6, name: "Second" };
    const api = setup(OWNER, {
      [`GET ${D}/expense`]: (r) => (r.headers.get("X-Tenant-Id") === "6" ? new Promise<Response>(() => {}) : json(200, expense)),
    }, "starter", [second]);
    renderAt("/dashboard/expense");
    const top = await region(en("dash.topSuppliers", { n: 5 }));
    await userEvent.click(within(top).getByRole("button", { name: /Supplier S/ }));
    useTenantChoice.setState({ id: 6 });
    await waitFor(() => expect(api.calls.some((c) => c.headers.get("X-Tenant-Id") === "6" && c.url.includes(`${D}/expense`))).toBe(true));
    expect(screen.queryByText("Supplier S")).not.toBeInTheDocument();
    expect(screen.queryByText("฿130,000.00")).not.toBeInTheDocument();
  });
});
