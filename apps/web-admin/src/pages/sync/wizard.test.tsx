import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/sync";
const target = { id: 1, name: "PO output", status: "ENABLED", last_check: { ok: true } };
const sources = { fields: [{ path: "header.po_no", group: "header", key: "po_no", name: "Order number", type: "text" }], tables: [{ path: "items.goods", group: "items", key: "goods", name: "Goods", columns: [{ path: "sku", key: "sku", name: "SKU", type: "text", group: "items" }] }], sys: [], views: [] };
const config = { revoke: "DELETE", steps: [
  { key: "header", name: "Header", table: "po_header", mode: "FIELDS", grain: { kind: "DOCUMENT" }, write: "REPLACE", link_column: "saiflow_job_id", columns: [{ column: "saiflow_job_id", source: { kind: "sys", name: "job_id" } }, { column: "po_no", source: { kind: "field", path: "header.po_no" } }] },
  { key: "lines", name: "Lines", table: "po_lines", mode: "FIELDS", grain: { kind: "LINE", table: "items.goods" }, write: "REPLACE", link_column: "saiflow_job_id", row_no_column: "row_no", columns: [{ column: "sku", source: { kind: "row", path: "sku" } }] },
] };
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [target] }),
    "GET /api/v1/admin/templates": () => json(200, { items: [{ id: 3, name: "Purchase Order", status: "ENABLED", current_version: { id: 1, version: 1 }, tenant_id: null }] }),
    [`GET ${prefix}/templates/3/sources`]: () => json(200, sources),
    [`GET ${prefix}/targets/1/tables`]: () => json(200, { items: [{ name: "po_header", column_count: 2 }, { name: "po_lines", column_count: 3 }] }),
    [`GET ${prefix}/targets/1/tables/po_header`]: () => json(200, { name: "po_header", columns: [], uniques: [] }),
    [`GET ${prefix}/targets/1/tables/po_lines`]: () => json(200, { name: "po_lines", columns: [], uniques: [] }),
    [`GET ${prefix}/templates/3/sample-jobs`]: () => json(200, { items: [] }),
    [`POST ${prefix}/rules/presets`]: () => json(200, { config }),
    [`POST ${prefix}/rules/validate`]: () => json(200, { errors: [], warnings: [] }),
    ...extra,
  });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });
async function select(label: string, option: string) {
  await userEvent.click(await screen.findByRole("combobox", { name: label }));
  const item = await waitFor(() => {
    const element = [...document.querySelectorAll<HTMLElement>(".ant-select-dropdown:not(.ant-slide-up-leave):not(.ant-select-dropdown-hidden) .ant-select-item-option-content")].find(element => element.textContent === option);
    expect(element).toBeDefined();
    return element!;
  });
  await userEvent.click(item);
}
async function chooseSource() {
  await select("Sync target", "PO output");
  await select("Template", "Purchase Order");
}
async function choosePreset() {
  await chooseSource();
  expect(await screen.findByText("Order number · header.po_no")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Header + lines" }));
  await select("Header target table", "po_header");
  await select("Lines target table", "po_lines");
  await select("Detail table", "Goods · items.goods");
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await screen.findByText("Step 1 · Header → po_header · One row per document");
}

it("header + lines preset fills two matched steps (AC-FR-ENTRY-012-14)", async () => {
  const api = setup(); renderAt("/sync/rules/new");
  await choosePreset();
  expect(screen.getByText("Step 2 · Lines → po_lines · One row per detail line")).toBeInTheDocument();
  expect(await api.bodies(`POST ${prefix}/rules/presets`)).toEqual([{ target_id: 1, template_id: 3, preset: "HEADER_LINES", mode: "FIELDS", step_tables: ["po_header", "po_lines"], detail_table: "items.goods" }]);
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
});

it("DDL suggestion is copyable and never executed (AC-FR-ENTRY-012-17)", async () => {
  const api = setup({ [`GET ${prefix}/templates/3/ddl-suggestion`]: () => json(200, { sql: "CREATE TABLE po_header (saiflow_job_id text PRIMARY KEY);" }) });
  renderAt("/sync/rules/new"); await chooseSource();
  await userEvent.click(await screen.findByRole("button", { name: "DDL suggestion" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText(/CREATE TABLE po_header/)).toBeInTheDocument();
  expect(within(dialog).getByText(/never executes this SQL/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: /copy/i })).toBeInTheDocument();
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
});

it("no enabled target explains the requirement and links to target setup", async () => {
  setup({ [`GET ${prefix}/targets`]: () => json(200, { items: [] }) }); renderAt("/sync/rules/new");
  expect(await screen.findByText("Add and enable a sync target first.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Add target" })).toHaveAttribute("href", "/sync/targets");
});

const personal = { tenant_id: 9, kind: "personal", name: "PO Owner", email: "po@example.test" };
const organization = { tenant_id: 12, kind: "organization", name: "Siam Parts", email: null };
const existing = { id: 7, name: "Existing PO", description: "", target_id: 1, template_id: 3, tenant_id: 9, tenant: personal, config, status: "PAUSED", version: 2, revision: 4 };

async function editChecklist() {
  renderAt("/sync/rules/7");
  await userEvent.click(await screen.findByRole("button", { name: "Next" }));
  await userEvent.click(await screen.findByRole("button", { name: "Next" }));
  await screen.findByLabelText("Name");
}

it("editing shows the current tenant and searches organizations before saving (AC-FR-ENTRY-010-19/20)", async () => {
  const api = setup({
    [`GET ${prefix}/rules/7`]: () => json(200, existing),
    "GET /api/v1/admin/templates/owners": request => {
      expect(new URL(request.url).searchParams.get("q")).toBe("Siam");
      return json(200, { items: [organization] });
    },
    [`PUT ${prefix}/rules/7`]: () => json(200, existing),
  });
  await editChecklist();
  expect(screen.getByRole("radio", { name: "Specific tenant" })).toBeChecked();
  expect(screen.getByText("Personal · PO Owner (po@example.test)")).toBeInTheDocument();
  const picker = screen.getByRole("combobox", { name: "Tenant" });
  await userEvent.type(picker, "Siam");
  await userEvent.click(await screen.findByText("Organization · Siam Parts"));
  await userEvent.click(screen.getByRole("button", { name: "Save as paused" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/rules/7`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/rules/7`)).toEqual([expect.objectContaining({ tenant_id: 12, revision: 4 })]);
});

it("editing can select all tenants explicitly (AC-FR-ENTRY-010-19/20)", async () => {
  const api = setup({ [`GET ${prefix}/rules/7`]: () => json(200, existing), [`PUT ${prefix}/rules/7`]: () => json(200, existing) });
  await editChecklist();
  await userEvent.click(screen.getByRole("radio", { name: "All tenants" }));
  await userEvent.click(screen.getByRole("button", { name: "Save as paused" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/rules/7`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/rules/7`)).toEqual([expect.objectContaining({ tenant_id: null })]);
});

it("new rule selects an organization by name and retains it across wizard steps (AC-FR-ENTRY-010-18)", async () => {
  const api = setup({
    "GET /api/v1/admin/templates/owners": () => json(200, { items: [organization] }),
    [`POST ${prefix}/rules`]: () => json(201, { ...existing, tenant_id: 12, tenant: organization }),
  });
  renderAt("/sync/rules/new");
  await choosePreset();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.type(screen.getByLabelText("Name"), "Organization PO");
  await userEvent.click(screen.getByRole("radio", { name: "Specific tenant" }));
  await userEvent.type(screen.getByRole("combobox", { name: "Tenant" }), "Siam");
  await userEvent.click(await screen.findByText("Organization · Siam Parts"));
  await userEvent.click(screen.getByRole("button", { name: "Previous" }));
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Organization · Siam Parts")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Save as paused" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules`)).toEqual([expect.objectContaining({ name: "Organization PO", tenant_id: 12 })]);
});

it("specific tenant without a selection blocks a new rule save (FR-ENTRY-010)", async () => {
  const api = setup();
  renderAt("/sync/rules/new");
  expect(screen.queryByRole("spinbutton", { name: "Tenant" })).not.toBeInTheDocument();
  await choosePreset();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.type(screen.getByLabelText("Name"), "Tenant PO");
  await userEvent.click(screen.getByRole("radio", { name: "Specific tenant" }));
  await userEvent.click(screen.getByRole("button", { name: "Save as paused" }));
  expect(await screen.findByText("Select a tenant." )).toBeInTheDocument();
  expect(api.count(`POST ${prefix}/rules`)).toBe(0);
  expect(screen.getByLabelText("Name")).toHaveValue("Tenant PO");
});

it("checklist warns about untested changes but saves as paused in one request", async () => {
  const api = setup({ [`POST ${prefix}/rules`]: () => json(201, { id: 7, name: "Paused PO", target_id: 1, template_id: 3, config, status: "PAUSED", version: 1, revision: 1, tenant_id: null }) });
  renderAt("/sync/rules/new"); await choosePreset();
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Latest configuration has a successful dry run: not completed")).toBeInTheDocument();
  await userEvent.type(screen.getByLabelText("Name"), "Paused PO");
  await userEvent.click(screen.getByRole("button", { name: "Save as paused" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules`)).toEqual([expect.objectContaining({ name: "Paused PO", config, status: "PAUSED" })]);
  expect(api.count(`POST ${prefix}/rules/7/status`)).toBe(0);
});
