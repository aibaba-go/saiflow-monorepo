import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/sync";
const rule = {
  id: 7, name: "PO header and lines", description: "Approved orders", target_id: 1,
  template_id: 3, tenant_id: 9, tenant: { tenant_id: 9, kind: "organization", name: "Siam Parts", email: null },
  status: "PAUSED", api_published: true, rule_code: "R_ABCDEFGH", version: 2, revision: 4,
  config: { steps: [] }, step_count: 2, failed_count: 0, last_success_at: null, last_failure_at: null,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
  created_by_admin_id: 1, updated_by_admin_id: 1,
};
const config = {
  main: {
    table: "orders", mode: "DOCUMENT", identity_columns: ["job_id"], job_column: "job_id",
    tenant_column: "tenant_id", synced_at_column: "synced_at", columns: [
      { column: "po_no", name: "poNumber", hidden: false },
      { column: "amount", name: "amount", hidden: false },
    ],
  },
  children: [{
    table: "order_lines", name: "lines", shape: "array", link_column: "job_id", parent_column: "job_id",
    tenant_column: "tenant_id", order_columns: ["row_no"],
    columns: [{ column: "item", name: "item", hidden: false }],
  }],
};
const column = (name: string, data_type = "text", scale: number | null = null) => ({
  name, data_type, char_max: null, precision: null, scale, nullable: false, has_default: false,
});
const configuration = {
  config, derived: true, issues: [], tables: {
    orders: { name: "orders", columns: [column("job_id"), column("tenant_id", "bigint"), column("synced_at", "timestamp with time zone"), column("po_no"), column("amount", "numeric", 2)], uniques: [["job_id"]], indexes: [["tenant_id", "synced_at"]] },
    order_lines: { name: "order_lines", columns: [column("job_id"), column("tenant_id", "bigint"), column("row_no", "integer"), column("item")], uniques: [["job_id", "row_no"]], indexes: [["job_id"]] },
  },
};

function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({
    [`GET ${prefix}/rules`]: () => json(200, { items: [rule] }),
    [`GET ${prefix}/targets`]: () => json(200, { items: [{ id: 1, name: "PO output", description: "", status: "ENABLED", host: "postgres", port: 5432, database: "sync_po", schema: "public", username: "writer", ssl_mode: "disable", password_configured: true, reader_username: "reader", reader_configured: true, rule_count: 1, last_check: null, revision: 1, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", created_by_admin_id: 1, updated_by_admin_id: 1 }] }),
    "GET /api/v1/admin/templates": () => json(200, { items: [{ id: 3, name: "Purchase Order", tenant_id: null }] }),
    [`GET ${prefix}/settings/runtime`]: () => json(200, { enabled: true, poll_seconds: 5, max_retries: 8, retry_first_seconds: 10, retry_max_seconds: 7200, job_timeout_seconds: 30, statement_timeout_seconds: 10, backfill_max_days: 31, backfill_max_jobs: 10000, revision: 0, updated_by_admin_id: null }),
    [`GET ${prefix}/rules/7/query-config`]: () => json(200, configuration),
    "GET /api/v1/admin/integration/apps": () => json(200, { items: [] }),
    ...extra,
  });
}

async function openDetail() {
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "API details" }));
  return screen.findByRole("dialog");
}

beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

it("opens the rule selected by a monitoring ruleCode link without showing unrelated rules", async () => {
  setup({ [`GET ${prefix}/rules`]: () => json(200, { items: [rule, { ...rule, id: 8, name: "Other rule", rule_code: "R_OTHERAAA" }] }) });
  renderAt("/sync/rules?ruleCode=R_ABCDEFGH");
  expect(await screen.findByText(rule.name)).toBeInTheDocument();
  expect(screen.queryByText("Other rule")).toBeNull();
});

it("shows independent publication status, a stable copyable code and an API filter", async () => {
  const api = setup();
  renderAt("/sync/rules");
  const row = (await screen.findByText(rule.name)).closest("tr")!;
  expect(within(row).getByText("Paused")).toBeInTheDocument();
  expect(within(row).getByText("Published")).toBeInTheDocument();
  expect(within(row).getByText("R_ABCDEFGH")).toBeInTheDocument();
  expect(within(row).getByRole("button", { name: "Copy rule code" })).toBeInTheDocument();
  await userEvent.click(screen.getByRole("combobox", { name: "API status" }));
  await userEvent.click(await screen.findByText("Published", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(api.calls.some(request => new URL(request.url).searchParams.get("api_status") === "PUBLISHED")).toBe(true));
});

it("shows three tabs and changes the nested sample when an output column is hidden", async () => {
  setup();
  const drawer = await openDetail();
  for (const name of ["Query configuration", "Call documentation", "Authorized apps"]) {
    expect(within(drawer).getByRole("tab", { name })).toBeInTheDocument();
  }
  const preview = await within(drawer).findByLabelText("JSON preview");
  expect(JSON.parse(preview.textContent!).items[0]).toEqual({ poNumber: "sample", amount: "1234.50", lines: [{ item: "sample" }] });
  expect(JSON.parse(preview.textContent!).processing).toEqual([{ recordId: "<recordId>", documentId: "<documentId>", version: "<version>", attemptId: "<attemptId>", attemptNumber: 0, retryCount: 0, retryLimit: 3 }]);
  await userEvent.click(within(drawer).getByRole("checkbox", { name: "Hide amount" }));
  expect(JSON.parse(preview.textContent!).items[0]).toEqual({ poNumber: "sample", lines: [{ item: "sample" }] });
});

it("saves query configuration with the current revision and preserves output aliases", async () => {
  const api = setup({ [`PUT ${prefix}/rules/7/query-config`]: () => json(200, configuration) });
  const drawer = await openDetail();
  await within(drawer).findByLabelText("JSON preview");
  await userEvent.click(within(drawer).getByRole("checkbox", { name: "Hide amount" }));
  await userEvent.click(within(drawer).getByRole("button", { name: "Save query configuration" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/rules/7/query-config`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/rules/7/query-config`)).toEqual([{
    revision: 4, config: { ...config, main: { ...config.main, columns: [{ column: "po_no", name: "poNumber", hidden: false }, { column: "amount", name: "amount", hidden: true }] } },
  }]);
});

it("documents POST header credentials, both mutually exclusive time inputs and no extra wrapper", async () => {
  setup();
  const drawer = await openDetail();
  await userEvent.click(within(drawer).getByRole("tab", { name: "Call documentation" }));
  const docs = await within(drawer).findByRole("region", { name: "Call documentation" });
  expect(docs.textContent).toContain("POST");
  expect(docs.textContent).toContain("appid:");
  expect(docs.textContent).toContain("appSecret: <appSecret>");
  expect(docs.textContent).toContain("yyyy-MM-dd HH:mm:ss");
  expect(docs.textContent).toContain("timestemp");
  expect(docs.textContent).toContain("1796058000000");
  expect(docs.textContent).not.toMatch(/token|stepKey/);
  for (const operation of ["query", "retry-query", "confirm", "fail"]) expect(docs.textContent).toContain(`POST /api/integration/v1/${operation}`);
  for (const field of ["recordId", "version", "attemptId"]) expect(docs.textContent).toContain(`<${field}>`);
  expect(docs.textContent).toMatch(/page 1 again/);
  expect(docs.textContent).toMatch(/same attempt.*not count twice/);
  expect(docs.textContent).toMatch(/shared request quota/);
  expect(docs.textContent).toContain("Retry-After");
});

it("shows every server validation issue and keeps the editable configuration", async () => {
  setup({ [`PUT ${prefix}/rules/7/query-config`]: () => json(422, {
    code: "integration_config_invalid", fields: ["main.tenant_column"], details: { issues: [
      { code: "tenant_missing", location: "main.tenant_column", message: "Select a tenant column.", fix: "Use tenant_id.", severity: "error", params: {} },
      { code: "index_missing", location: "main.identity_columns", message: "A stable unique key is required.", fix: "Select job_id.", severity: "error", params: {} },
    ] },
  }) });
  const drawer = await openDetail();
  await within(drawer).findByLabelText("JSON preview");
  await userEvent.click(within(drawer).getByRole("button", { name: "Save query configuration" }));
  expect(await within(drawer).findByText("Select a tenant column.")).toBeInTheDocument();
  expect(within(drawer).getByText("A stable unique key is required.")).toBeInTheDocument();
  expect(within(drawer).getByLabelText("JSON preview")).toHaveTextContent("poNumber");
});

it("allows manual main and child relationships and single-object previews", async () => {
  setup();
  const drawer = await openDetail();
  await within(drawer).findByLabelText("JSON preview");
  expect(within(drawer).getByRole("combobox", { name: "Main table" })).toBeInTheDocument();
  expect(within(drawer).getByRole("combobox", { name: "Stable identity columns" })).toBeInTheDocument();
  await userEvent.clear(within(drawer).getByRole("textbox", { name: "Nested name" }));
  await userEvent.type(within(drawer).getByRole("textbox", { name: "Nested name" }), "detail");
  await userEvent.click(within(drawer).getByRole("combobox", { name: "Nested shape" }));
  await userEvent.click(await screen.findByText("Object", { selector: ".ant-select-item-option-content" }));
  expect(JSON.parse(within(drawer).getByLabelText("JSON preview").textContent!).items[0]).toEqual({ poNumber: "sample", amount: "1234.50", detail: { item: "sample" } });
});

it("refreshes a conflicting configuration and requires a new explicit save", async () => {
  let conflict = false;
  const api = setup({
    [`GET ${prefix}/rules/7`]: () => json(200, { ...rule, revision: 5 }),
    [`GET ${prefix}/rules/7/query-config`]: () => json(200, conflict ? { ...configuration, config: { ...config, main: { ...config.main, columns: [{ column: "po_no", name: "newNumber", hidden: false }] } } } : configuration),
    [`PUT ${prefix}/rules/7/query-config`]: () => { conflict = true; return json(409, { code: "sync_revision_conflict" }); },
  });
  const drawer = await openDetail();
  await within(drawer).findByLabelText("JSON preview");
  await userEvent.click(within(drawer).getByRole("button", { name: "Save query configuration" }));
  expect(await within(drawer).findByText(/changed.*refresh/i)).toBeInTheDocument();
  await waitFor(() => expect(within(drawer).getByLabelText("JSON preview")).toHaveTextContent("newNumber"));
  expect(api.count(`PUT ${prefix}/rules/7/query-config`)).toBe(1);
});

it("only lists apps with an exact grant for the selected rule", async () => {
  setup({ "GET /api/v1/admin/integration/apps": () => json(200, { items: [
    { id: 2, name: "ERP", appid: "app_erp", app_secret: "not-for-docs", enabled: true, description: "", rate_per_minute: 60, max_concurrency: 2, previous_secret_expires_at: null, last_called_at: null, revision: 1, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", grants: [{ tenant_id: 9, rule_id: 7, rule_code: "R_ABCDEFGH", rule_name: rule.name, tenant: rule.tenant }] },
    { id: 3, name: "Unrelated", appid: "app_other", app_secret: "other-secret", enabled: true, description: "", rate_per_minute: 60, max_concurrency: 2, previous_secret_expires_at: null, last_called_at: null, revision: 1, created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", grants: [{ tenant_id: 9, rule_id: 8, rule_code: "R_OTHERABC", rule_name: "Other", tenant: rule.tenant }] },
  ] }) });
  const drawer = await openDetail();
  await userEvent.click(within(drawer).getByRole("tab", { name: "Authorized apps" }));
  expect(await within(drawer).findByText("ERP")).toBeInTheDocument();
  expect(within(drawer).queryByText("Unrelated")).not.toBeInTheDocument();
  expect(drawer.textContent).not.toContain("not-for-docs");
  expect(JSON.stringify(localStorage)).not.toContain("not-for-docs");
  expect(JSON.stringify(sessionStorage)).not.toContain("not-for-docs");
});
