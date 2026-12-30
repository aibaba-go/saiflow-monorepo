/** Payments, attention list, directory, template mapping and the own tax ID
 * (FR-REPORT-026, 028, 031, 032, 038, 040..044, FR-SYS-211). */
import { configure, screen, waitFor, within } from "@testing-library/react";
import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import type { AttentionGroup, BusinessDocument, InvoiceLink } from "../dashboards/documents";
import { bangkokToday, isoOf } from "../dashboards/dates";
import { useDashboards } from "../dashboards/store";
import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn, userEvent } from "../test/app";
import { ORG, PERSONAL, type UsableTenant } from "../test/fixtures";
import { json, type MockApi } from "../test/mockApi";

const DASH = "/api/v1/business-dashboards";
const DOC = "/api/v1/business-documents";
const OWNER: UsableTenant = { ...ORG, is_owner: true, role: null, permissions: [] };
const owed = { amount: "0.00", documents: 0, aging: [] };
const none = { from: "2026-10-01", to: "2026-10-31", value: null, change_pct: null };
const page = {
  from: "2026-11-01", to: "2026-11-30", cutoff: "2026-11-30", amount: { value: "0.00", previous: none, year_before: none }, documents: 0,
  previous_documents: 0, trend: { year: 2026, values: Array(12).fill(null), previous: null }, ranking: [], top1_share_pct: null, top3_share_pct: null,
  discount: "0.00", vat: "0.00", owed, duplicate_groups: 0, duplicate_scans: 0, discount_ranking: [], due_soon: [],
};
const row = (over = {}) => ({
  job_id: "j-1", scan_job_ids: ["j-1"], doc_type: "INVOICE", direction: "EXPENSE", doc_no: "IV-1", doc_date: "2026-11-02", counterparty: "4",
  counterparty_name: "Supplier S", tax_id: null, tax_id_from_directory: false, salesman: null, due_date: "2026-12-17", due_source: "PRINTED",
  payment_date: null, paid_at_issue: false, base: "85678.85", discount: "0.00", vat: "5997.52", total: "91676.37", paid: "50000.00",
  unpaid: "41676.37", status: "PARTIAL", owed_at_cutoff: "41676.37", can_edit: true, ...over,
});
const doc = (over: Partial<BusinessDocument> = {}): BusinessDocument => ({
  job_id: "j-1", counted_job_id: "j-1", state: "OK", issues: [], doc_type: "INVOICE", direction: "EXPENSE", counterparty_id: 4, standalone: false,
  doc_no: "IV-1", doc_date: "2026-11-02", total_amount: "91676.37", status: "PARTIAL", due_date: "2026-12-17", due_source: "PRINTED",
  payment_date: "2026-12-01", paid_amount: "50000.00", unpaid_amount: "41676.37", paid_at_issue: false, can_edit: true,
  payments: [{ id: 8, paid_on: "2026-12-01", amount: "50000.00", source: "MANUAL", receipt_job_id: null }], links: [], ...over,
});
const org = {
  tenant_id: 5, name: "Siam Tools", contact_phone: "0812345678", address: null, status: "active", verification_status: "none", member_count: 1,
  created_at: "2026-01-01T00:00:00Z", member_limit: null, seats_used: 1, tax_id: "0105500000001", tax_id_verified: false,
};
const usage = {
  plan: { code: "starter", name: "Starter" }, source: "admin", ends_at: null, quota: null, used: 0, remaining: null, member_limit: null,
  active: true, reminder: null, free_remaining: 0, free_expires_at: null, free_paused: false,
};
const refused = (status: number, code: string, fields: string[] | null = null, details: object | null = null) => json(status, { code, message_key: "x", fields, details });

function setup(routes: Parameters<typeof signedIn>[0] = {}, tenant: UsableTenant = OWNER, tenants: UsableTenant[] = [PERSONAL, tenant]): MockApi {
  if (tenant.kind === "organization") localStorage.setItem("saiflow.pc.tenant.7", String(tenant.tenant_id));
  return signedIn(
    {
      "GET /api/v1/billing/usage": () => json(200, usage),
      "GET /api/v1/organizations/5": () => json(200, org),
      [`GET ${DASH}/expense`]: () => json(200, page),
      [`GET ${DASH}/attention`]: () => json(200, { count: 0, groups: [] }),
      [`GET ${DASH}/expense/documents`]: () => json(200, {
        cutoff: "2026-11-30", page: 1, page_size: 10, items: [row()],
        totals: { documents: 1, base: "0.00", discount: "0.00", vat: "0.00", total: "0.00", paid: "0.00", unpaid: "0.00", owed_at_cutoff: "0.00" },
      }),
      [`GET ${DOC}/j-1`]: () => json(200, doc()),
      ...routes,
    },
    { tenants },
  );
}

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

const openPayments = async () => {
  await userEvent.click(await screen.findByRole("button", { name: `${en("pay.markPaid")} IV-1` }));
  return screen.findByRole("dialog");
};

describe("mark as paid (FR-REPORT-031)", () => {
  it("fills in today and the unpaid amount, and records them", async () => {
    let paid = false;
    const api = setup({
      [`GET ${DOC}/j-1`]: () => json(200, paid ? doc({ status: "PAID", unpaid_amount: "0.00", paid_amount: "91676.37" }) : doc()),
      [`POST ${DOC}/j-1/payments`]: () => { paid = true; return json(201, doc({ status: "PAID", unpaid_amount: "0.00" })); },
    });
    renderAt("/dashboard/expense");
    const dialog = await openPayments();
    const form = await within(dialog).findByRole("form", { name: en("pay.add") });
    expect(within(form).getByRole("textbox", { name: en("pay.amount") })).toHaveValue("41676.37");
    const before = api.count(`GET ${DASH}/expense`);
    await userEvent.click(within(form).getByRole("button", { name: en("pay.markPaid") }));
    await waitFor(() => expect(within(dialog).getByTestId("pay-unpaid")).toHaveTextContent("฿0.00"));
    expect(await api.bodies(`POST ${DOC}/j-1/payments`)).toEqual([{ paid_on: isoOf(bangkokToday()), amount: "41676.37" }]);
    expect(within(dialog).queryByRole("form")).not.toBeInTheDocument();
    expect(api.count(`GET ${DASH}/expense`)).toBeGreaterThan(before); // the figures follow
  });

  it("explains a refused amount and stays open (AC-FR-REPORT-031-02)", async () => {
    const api = setup({ [`POST ${DOC}/j-1/payments`]: () => refused(422, "payment_exceeds_unpaid", ["amount"], { unpaid_amount: "41676.37" }) });
    renderAt("/dashboard/expense");
    const dialog = await openPayments();
    const amount = await within(dialog).findByRole("textbox", { name: en("pay.amount") });
    await userEvent.clear(amount);
    await userEvent.type(amount, "abc{Enter}");
    expect(await within(dialog).findByText(en("pay.badAmount"))).toBeInTheDocument();
    expect(api.count(`POST ${DOC}/j-1/payments`)).toBe(0);
    await userEvent.clear(amount);
    await userEvent.type(amount, "50,000{Enter}");
    expect(await within(dialog).findByText(en("pay.exceedsUnpaid", { amount: "฿41,676.37" }))).toBeInTheDocument();
    expect(await api.bodies(`POST ${DOC}/j-1/payments`)).toMatchObject([{ amount: "50000" }]);
  });

  it("goes back a page when the last row of the last page is settled", async () => {
    let documents = 11;
    const api = setup({
      [`GET ${DASH}/expense/documents`]: (r) => {
        const n = Number(new URL(r.url).searchParams.get("page"));
        const items = n === 1 ? Array.from({ length: 10 }, (_, i) => row({ job_id: `a-${i}`, doc_no: `A-${i}` })) : documents > 10 ? [row()] : [];
        return json(200, { cutoff: "2026-11-30", page: n, page_size: 10, items, totals: { documents, base: "0.00", discount: "0.00", vat: "0.00", total: "0.00", paid: "0.00", unpaid: "0.00", owed_at_cutoff: "0.00" } });
      },
      [`POST ${DOC}/j-1/payments`]: () => { documents = 10; return json(201, doc()); },
    });
    renderAt("/dashboard/expense");
    await userEvent.click(await screen.findByRole("listitem", { name: "2" }));
    const dialog = await openPayments();
    const form = await within(dialog).findByRole("form", { name: en("pay.add") });
    await userEvent.click(within(form).getByRole("button", { name: en("pay.markPaid") }));
    expect(await screen.findByText("A-0")).toBeInTheDocument();
    expect(api.count(`POST ${DOC}/j-1/payments`)).toBe(1);
  });

  it("deletes a payment after asking", async () => {
    const api = setup({ [`DELETE ${DOC}/j-1/payments/8`]: () => json(200, doc()) });
    renderAt("/dashboard/expense");
    const dialog = await openPayments();
    await userEvent.click(await within(dialog).findByRole("button", { name: en("pay.delete") }));
    expect(api.count(`DELETE ${DOC}/j-1/payments/8`)).toBe(0);
    await userEvent.click(await screen.findByRole("button", { name: en("common.confirm") }));
    await waitFor(() => expect(api.count(`DELETE ${DOC}/j-1/payments/8`)).toBe(1));
  });

  it("someone who may only look gets no form (AC-FR-REPORT-031-03)", async () => {
    setup({
      [`GET ${DASH}/expense/documents`]: () => json(200, { cutoff: "2026-11-30", page: 1, page_size: 10, items: [row({ can_edit: false })], totals: { documents: 1, base: "0.00", discount: "0.00", vat: "0.00", total: "0.00", paid: "0.00", unpaid: "0.00", owed_at_cutoff: "0.00" } }),
      [`GET ${DOC}/j-1`]: () => json(200, doc({ can_edit: false })),
    });
    renderAt("/dashboard/expense");
    await userEvent.click(await screen.findByRole("button", { name: `${en("pay.title")} IV-1` }));
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(en("pay.readOnly"))).toBeInTheDocument();
    expect(within(dialog).queryByRole("form")).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: en("pay.delete") })).not.toBeInTheDocument();
  });

  it("a cash invoice can be changed to unpaid (AC-FR-REPORT-044-02)", async () => {
    let unpaid = false;
    const cash = () => doc({ payments: [], paid_at_issue: true, ...(unpaid ? { status: "UNPAID", unpaid_amount: "91676.37", paid_amount: "0.00", due_date: "2026-11-02", payment_date: null } : { status: "PAID", unpaid_amount: "0.00", paid_amount: "91676.37", due_date: null, payment_date: "2026-11-02" }) });
    const api = setup({ [`GET ${DOC}/j-1`]: () => json(200, cash()), [`PATCH ${DOC}/j-1`]: () => { unpaid = true; return json(200, cash()); } });
    renderAt("/dashboard/expense");
    const dialog = await openPayments();
    await userEvent.click(await within(dialog).findByRole("button", { name: en("pay.notPaid") }));
    expect(await within(dialog).findByRole("form", { name: en("pay.add") })).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: en("pay.wasPaid") })).toBeInTheDocument();
    expect(await api.bodies(`PATCH ${DOC}/j-1`)).toEqual([{ unpaid: true }]);
  });
});

describe("needs attention (FR-REPORT-032, 038)", () => {
  const groups: AttentionGroup[] = (
    [
      ["payment_suggestion", { invoice_no: "IV-5" }], ["direction_unknown", {}], ["invoice_not_found", { invoice_no: "IV-404" }], ["standalone_invoice_found", {}],
      ["incomplete", { issues: ["missing_total_amount"] }], ["currency_not_thb", {}], ["failed", {}], ["template_unmapped", { template_id: 12, template_name: "Own form" }],
      ["counterparty_ambiguous", {}], ["counterparty_no_tax_id", { counterparty_id: 4, counterparty_name: "No Tax Ltd." }],
    ] as const
  ).map(([reason, over], i) => ({ reason, count: 1, items: [{ job_id: `r-${i}`, doc_type: "RECEIPT", doc_no: `NO-${i}`, doc_date: "2026-12-20", seller_name: "S", buyer_name: "B", issues: [], template_id: null, template_name: null, invoice_no: null, counterparty_id: null, counterparty_name: null, can_edit: true, ...over }] }) as AttentionGroup);
  const open = async () => {
    await userEvent.click(await screen.findByRole("button", { name: new RegExp(en("att.title")) }));
    return screen.findByRole("dialog");
  };
  const group = (drawer: HTMLElement, reason: AttentionGroup["reason"]) => within(drawer).findByRole("region", { name: en(`att.${reason}`) });

  it("every reason says what to do, and offers it", async () => {
    const api = setup({
      [`GET ${DASH}/attention`]: () => json(200, { count: 10, groups }),
      "GET /api/v1/counterparties": () => json(200, { total: 1, page: 1, page_size: 20, can_edit: true, items: [{ id: 9, name: "Twin", tax_id: "0105500000009", other_tax_ids: [], is_supplier: true, is_customer: false, other_names: [], documents: 1 }] }),
      [`PATCH ${DOC}/r-1`]: () => json(200, doc()), [`PATCH ${DOC}/r-2`]: () => json(200, doc()), [`PATCH ${DOC}/r-3`]: () => json(200, doc()), [`PATCH ${DOC}/r-8`]: () => json(200, doc()),
      [`POST ${DOC}/r-6/retry`]: () => json(200, doc()),
    });
    renderAt("/dashboard/expense");
    const drawer = await open();
    for (const g of groups) expect(await group(drawer, g.reason)).toHaveTextContent(en(`att.${g.reason}.hint`));
    const click = async (reason: AttentionGroup["reason"], label: Parameters<typeof en>[0], path: string) => {
      const n = api.count(path);
      await userEvent.click(within(await group(drawer, reason)).getByRole("button", { name: en(label) }));
      await waitFor(() => expect(api.count(path)).toBe(n + 1));
      await screen.findAllByText(en("att.done"));
    };
    await click("direction_unknown", "att.isExpense", `PATCH ${DOC}/r-1`);
    await click("invoice_not_found", "att.countReceipt", `PATCH ${DOC}/r-2`);
    await click("standalone_invoice_found", "att.useAsProof", `PATCH ${DOC}/r-3`);
    await click("failed", "common.retry", `POST ${DOC}/r-6/retry`);
    expect(await api.bodies(`PATCH ${DOC}/r-1`)).toEqual([{ direction: "EXPENSE" }]);
    expect(await api.bodies(`PATCH ${DOC}/r-2`)).toEqual([{ standalone: true }]);
    expect(await api.bodies(`PATCH ${DOC}/r-3`)).toEqual([{ standalone: false }]);
    await userEvent.click(within(await group(drawer, "counterparty_ambiguous")).getByRole("combobox", { name: en("att.chooseCompany") }));
    await userEvent.click(await screen.findByText("Twin · 0105500000009"));
    await waitFor(async () => expect(await api.bodies(`PATCH ${DOC}/r-8`)).toEqual([{ counterparty_id: 9 }]));
    expect(await group(drawer, "incomplete")).toHaveTextContent(en("att.unreadable", { fields: en("att.field.total_amount") }));
    expect(within(await group(drawer, "template_unmapped")).getByRole("link", { name: "Own form" })).toHaveAttribute("href", "/templates/12");
    expect(within(await group(drawer, "counterparty_no_tax_id")).getByRole("link", { name: en("dash.addTaxId") })).toHaveAttribute("href", "/counterparties?q=No%20Tax%20Ltd.");
  });

  it("a receipt larger than the invoice shows the difference (AC-FR-REPORT-032-03)", async () => {
    const link: InvoiceLink = { invoice_no_key: "A/5", invoice_no: "A/5", status: "SUGGESTED", invoice_found: true, invoice_job_id: "j-1", can_confirm: true, suggested_paid_on: "2026-12-20", suggested_amount: "41676.37", excess: "8323.63" };
    let status: InvoiceLink["status"] = "SUGGESTED";
    const receipt = () => doc({ job_id: "r-0", doc_type: "RECEIPT", doc_no: "RC-7", status: null, unpaid_amount: null, paid_amount: null, payments: [], links: [{ ...link, status }] });
    const api = setup({
      [`GET ${DASH}/attention`]: () => json(200, { count: 1, groups: groups.slice(0, 1) }),
      [`GET ${DOC}/r-0`]: () => json(200, receipt()),
      [`POST ${DOC}/r-0/links/A%2F5/confirm`]: () => { status = "CONFIRMED"; return json(200, receipt()); },
    });
    renderAt("/dashboard/expense");
    const drawer = await open();
    await userEvent.click(within(await group(drawer, "payment_suggestion")).getByRole("button", { name: en("att.review") }));
    const card = await screen.findByRole("region", { name: `${en("pay.forInvoice")} A/5` });
    expect(card).toHaveTextContent("The receipt is ฿8,323.63 more than what the invoice still owes.");
    await userEvent.click(within(card).getByRole("button", { name: en("pay.confirmSuggestion") }));
    expect(await screen.findByText(en("pay.link.CONFIRMED"))).toBeInTheDocument();
    expect(await api.bodies(`POST ${DOC}/r-0/links/A%2F5/confirm`)).toEqual([{ paid_on: "2026-12-20", amount: "41676.37" }]);
  });
});

describe("directory (FR-REPORT-042)", () => {
  const LIST = "GET /api/v1/counterparties";
  const party = (id: number, name: string, over = {}) => ({ id, name, tax_id: null, other_tax_ids: [], is_supplier: true, is_customer: false, other_names: [], documents: 2, ...over });
  const items = [party(1, "S Co., Ltd.", { tax_id: "0105500000002" }), party(2, "S Company"), party(3, "Unused", { documents: 0 })];
  const list = (can_edit = true) => () => json(200, { total: 3, page: 1, page_size: 20, can_edit, items });
  const line = async (name: string) => (await screen.findByText(name)).closest("tr")!;

  it("adds a tax ID and says who already has it (AC-FR-REPORT-042-01)", async () => {
    let taken = true;
    const api = setup({
      [LIST]: list(),
      "PUT /api/v1/counterparties/2": () => (taken ? refused(409, "counterparty_tax_id_taken", ["tax_id"], { counterparty_id: 1, name: "S Co., Ltd." }) : json(200, items[1])),
    });
    renderAt("/counterparties?q=S");
    await userEvent.click(within(await line("S Company")).getByRole("button", { name: en("common.edit") }));
    const dialog = await screen.findByRole("dialog");
    // the busy icon of an earlier click stays in jsdom and is read as part of the name
    const save = () => userEvent.click(within(dialog).getByRole("button", { name: new RegExp(`${en("common.save")}$`) }));
    const tax = within(dialog).getByRole("textbox", { name: en("cp.taxId") });
    await userEvent.type(tax, "010550000000");
    await save();
    expect(await within(dialog).findByText(en("cp.badTaxId"))).toBeInTheDocument();
    expect(api.count("PUT /api/v1/counterparties/2")).toBe(0);
    await userEvent.type(tax, "2");
    await save();
    expect(await within(dialog).findByText(en("cp.taxTaken", { name: "S Co., Ltd." }))).toBeInTheDocument();
    taken = false;
    await save();
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    expect((await api.bodies("PUT /api/v1/counterparties/2"))[1]).toEqual({ name: "S Company", tax_id: "0105500000002", is_supplier: true, is_customer: false, other_names: [], other_tax_ids: [] });
    expect(new URL(api.calls.find((c) => c.url.includes("/counterparties"))!.url).searchParams.get("q")).toBe("S");
  });

  it("merges after saying what happens (AC-FR-REPORT-042-02)", async () => {
    const api = setup({ [LIST]: list(), "POST /api/v1/counterparties/1/merge": () => json(200, items[0]) });
    renderAt("/counterparties");
    await userEvent.click(within(await line("S Co., Ltd.")).getByRole("button", { name: en("cp.mergeAction") }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByRole("button", { name: en("cp.merge") })).toBeDisabled();
    await userEvent.click(within(dialog).getByRole("combobox"));
    await userEvent.click(await screen.findByText("S Company", { selector: ".ant-select-item-option-content" }));
    expect(within(dialog).getByText(en("cp.mergeBody", { source: "S Company", n: 2, target: "S Co., Ltd." }))).toBeInTheDocument();
    await userEvent.click(within(dialog).getByRole("button", { name: en("cp.merge") }));
    await waitFor(async () => expect(await api.bodies("POST /api/v1/counterparties/1/merge")).toEqual([{ source_id: 2 }]));
  });

  it("only unused companies can be deleted; a reader changes nothing", async () => {
    setup({ [LIST]: list() });
    const { unmount } = renderAt("/counterparties");
    expect(within(await line("Unused")).getByRole("button", { name: en("cp.delete") })).toBeInTheDocument();
    expect(within(await line("S Company")).queryByRole("button", { name: en("cp.delete") })).not.toBeInTheDocument();
    unmount();
    setup({ [LIST]: list(false) }, { ...ORG, permissions: ["report_view", "data_browse"] });
    renderAt("/counterparties");
    expect(within(await line("S Company")).queryByRole("button")).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: en("cp.add") })).not.toBeInTheDocument();
  });

  it("does not exist without data_browse (AC-FR-REPORT-042-03)", async () => {
    const api = setup({ [LIST]: list() }, { ...ORG, permissions: ["report_view"] });
    renderAt("/counterparties");
    expect(await screen.findByText(en("common.notFound"))).toBeInTheDocument();
    expect(within(screen.getByRole("menu")).queryByRole("link", { name: en("nav.counterparties") })).not.toBeInTheDocument();
    expect(api.count(LIST)).toBe(0);
  });
});

describe("own tax ID (FR-SYS-211)", () => {
  const routes = (over = {}) => ({
    "GET /api/v1/organizations/5": () => json(200, { ...org, ...over }),
    "GET /api/v1/organizations/5/members": () => json(200, []),
    "GET /api/v1/organizations/5/invitations": () => json(200, []),
    "GET /api/v1/organizations/5/roles": () => json(200, []),
    "GET /api/v1/organizations/5/verification": () => json(200, { status: "none", legal_name: null, tax_id: null, registered_address: null, reject_reason: null }),
  });

  it("the owner enters 13 digits (AC-FR-SYS-211-01, 02)", async () => {
    const api = setup({ ...routes({ tax_id: null }), "PUT /api/v1/organizations/5/tax-id": () => json(200, org) });
    renderAt("/org");
    const card = await screen.findByTestId("org-tax-id");
    await userEvent.click(within(card).getByRole("button", { name: en("dash.addTaxId") }));
    const input = within(card).getByRole("textbox");
    await userEvent.type(input, "123{Enter}");
    expect(await within(card).findByText(en("field.tax_id"))).toBeInTheDocument();
    expect(api.count("PUT /api/v1/organizations/5/tax-id")).toBe(0);
    await userEvent.clear(input);
    await userEvent.type(input, "0105500000001{Enter}");
    await waitFor(() => expect(within(card).queryByRole("textbox")).not.toBeInTheDocument());
    expect(await api.bodies("PUT /api/v1/organizations/5/tax-id")).toEqual([{ tax_id: "0105500000001" }]);
  });

  it.each([
    ["verified (AC-FR-SYS-211-03)", OWNER, { tax_id_verified: true }],
    ["a member", { ...ORG, permissions: ["member_manage"] } as UsableTenant, {}],
  ])("%s: shown, not changed", async (_, tenant, over) => {
    setup(routes(over), tenant);
    renderAt("/org");
    const card = await screen.findByTestId("org-tax-id");
    expect(card).toHaveTextContent("0105500000001");
    expect(within(card).queryByRole("button")).not.toBeInTheDocument();
  });
});

describe("dashboards opened in the personal account (AC-FR-REPORT-024-04)", () => {
  it("offers the organizations to open", async () => {
    setup({}, PERSONAL, [PERSONAL, OWNER]);
    renderAt("/dashboard/expense");
    expect(await screen.findByText(en("dash.orgOnly"))).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Siam Tools" }));
    expect(await screen.findByTestId("page-dashboard-expense")).toBeInTheDocument();
  });

  it("without an organization: how to get one", async () => {
    setup({}, PERSONAL, [PERSONAL]);
    renderAt("/dashboard");
    expect(await screen.findByText(en("dash.orgNone"))).toBeInTheDocument();
    expect(screen.getByRole("link", { name: en("dash.orgApply") })).toHaveAttribute("href", "/org/apply");
  });
});
