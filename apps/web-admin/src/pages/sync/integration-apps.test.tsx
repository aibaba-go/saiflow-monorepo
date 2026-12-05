import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/integration";
const tenant = { tenant_id: 9, kind: "organization", name: "Siam Parts", email: null };
const otherTenant = { tenant_id: 12, kind: "personal", name: "Somchai", email: "somchai@example.test" };
const rule = {
  id: 7, name: "Orders", description: "", target_id: 1, template_id: 3, tenant_id: null, tenant: null,
  status: "ACTIVE", api_published: true, rule_code: "R_ABCDEFGH", version: 2, revision: 4,
  config: { steps: [] }, step_count: 1, failed_count: 0, last_success_at: null, last_failure_at: null,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z", created_by_admin_id: 1, updated_by_admin_id: 1,
};
const app = {
  id: 2, name: "ERP", appid: "app_erp_complete", app_secret: "full-secret-not-masked", enabled: true,
  description: "Stock consumer", rate_per_minute: 60, max_concurrency: 2, previous_secret_expires_at: null,
  last_called_at: "2026-12-01T01:00:00Z", revision: 3,
  created_at: "2026-12-01T00:00:00Z", updated_at: "2026-12-01T00:00:00Z",
  grants: [{ tenant_id: 9, rule_id: 7, rule_code: "R_ABCDEFGH", rule_name: "Orders", tenant }],
};

function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({
    [`GET ${prefix}/apps`]: () => json(200, { items: [app] }),
    [`GET ${prefix}/apps/2`]: () => json(200, app),
    "GET /api/v1/admin/sync/rules": () => json(200, { items: [rule, { ...rule, id: 8, name: "Invoices", rule_code: "R_INVOICEA" }] }),
    "GET /api/v1/admin/templates/owners": () => json(200, { items: [tenant, otherTenant] }),
    ...extra,
  });
}
function expectNoStoredSecret(secret = app.app_secret) {
  expect(JSON.stringify(localStorage)).not.toContain(secret);
  expect(JSON.stringify(sessionStorage)).not.toContain(secret);
}

beforeEach(() => { localStorage.clear(); sessionStorage.clear(); useLanguage.getState().setLang("en"); });

it("shows and copies complete credentials, grant summary and recent call without masking", async () => {
  setup();
  const clipboard = vi.spyOn(navigator.clipboard, "writeText");
  renderAt("/sync/apps");
  const row = (await screen.findByText("ERP")).closest("tr")!;
  expect(row).toHaveTextContent("app_erp_complete");
  expect(row).toHaveTextContent("full-secret-not-masked");
  expect(row).toHaveTextContent("Siam Parts");
  expect(row).toHaveTextContent("R_ABCDEFGH");
  expect(row).toHaveTextContent("2026-12-01 08:00");
  await userEvent.click(within(row).getByRole("button", { name: "Copy appid" }));
  await userEvent.click(within(row).getByRole("button", { name: "Copy appSecret" }));
  expect(clipboard.mock.calls.map(([text]) => text)).toEqual(["app_erp_complete", "full-secret-not-masked"]);
  expect(within(row).queryByRole("button", { name: /show|hide/i })).toBeNull();
  expectNoStoredSecret();
});

it("maintains tenant and rule grant pairs without creating cross-product permissions", async () => {
  const api = setup({ [`PUT ${prefix}/apps/2`]: () => json(200, app) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add grant pair" }));
  const pairs = within(dialog).getAllByRole("group", { name: /Grant pair/ });
  await userEvent.type(within(pairs[1]!).getByRole("combobox", { name: "Tenant" }), "Somchai");
  await userEvent.click(await screen.findByText("Personal · Somchai (somchai@example.test)"));
  await userEvent.click(within(pairs[1]!).getByRole("combobox", { name: "Published rule" }));
  await userEvent.click(await screen.findByText("Invoices · R_INVOICEA", { selector: ".ant-select-item-option-content" }));
  await userEvent.clear(within(dialog).getByLabelText("Requests per minute"));
  await userEvent.type(within(dialog).getByLabelText("Requests per minute"), "120");
  await userEvent.clear(within(dialog).getByLabelText("Concurrent requests"));
  await userEvent.type(within(dialog).getByLabelText("Concurrent requests"), "4");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save app" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/apps/2`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/apps/2`)).toEqual([{
    name: "ERP", description: "Stock consumer", rate_per_minute: 120, max_concurrency: 4, revision: 3,
    grants: [{ tenant_id: 9, rule_id: 7 }, { tenant_id: 12, rule_id: 8 }],
  }]);
  expectNoStoredSecret();
});

it("creates an enabled app and removes a grant pair before saving", async () => {
  const api = setup({ [`POST ${prefix}/apps`]: () => json(201, { ...app, id: 3, name: "New client" }) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "New app" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByLabelText("App name"), "New client");
  await userEvent.click(within(dialog).getByRole("button", { name: "Add grant pair" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Remove grant pair" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Save app" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/apps`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/apps`)).toEqual([{ name: "New client", description: "", rate_per_minute: 60, max_concurrency: 2, enabled: true, grants: [] }]);
  expectNoStoredSecret();
});

it.each([null, "2026-12-20T00:00:00+07:00"])("rotates the secret with explicit previous-secret expiry %s", async expiry => {
  let current = { ...app };
  const api = setup({
    [`GET ${prefix}/apps`]: () => json(200, { items: [current] }),
    [`POST ${prefix}/apps/2/rotate`]: () => { current = { ...app, app_secret: "rotated-complete-secret", revision: 4 }; return json(200, current); },
  });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Rotate secret" }));
  const dialog = await screen.findByRole("dialog");
  if (expiry) {
    await userEvent.click(within(dialog).getByRole("radio", { name: "Expire at a chosen time" }));
    await userEvent.type(within(dialog).getByLabelText("Previous secret expires at"), expiry);
  }
  await userEvent.click(within(dialog).getByRole("button", { name: "Rotate secret" }));
  expect(await screen.findByText("rotated-complete-secret")).toBeInTheDocument();
  expect(await api.bodies(`POST ${prefix}/apps/2/rotate`)).toEqual([{ previous_expires_at: expiry, revision: 3 }]);
  expectNoStoredSecret("rotated-complete-secret");
});

it("requires confirmation for status changes and sends the current revision", async () => {
  let current = { ...app };
  const api = setup({
    [`GET ${prefix}/apps`]: () => json(200, { items: [current] }),
    [`POST ${prefix}/apps/2/status`]: () => { current = { ...app, enabled: false, revision: 4 }; return json(200, current); },
  });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Disable" }));
  expect(api.count(`POST ${prefix}/apps/2/status`)).toBe(0);
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  expect(await screen.findByText("Disabled")).toBeInTheDocument();
  expect(await api.bodies(`POST ${prefix}/apps/2/status`)).toEqual([{ enabled: false, revision: 3 }]);
  expectNoStoredSecret();
});

it("refreshes conflicting apps and does not automatically retry the edit", async () => {
  let conflict = false;
  const api = setup({
    [`GET ${prefix}/apps`]: () => json(200, { items: [{ ...app, name: conflict ? "Changed ERP" : "ERP", revision: conflict ? 4 : 3 }] }),
    [`PUT ${prefix}/apps/2`]: () => { conflict = true; return json(409, { code: "integration_revision_conflict" }); },
  });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Save app" }));
  expect(await screen.findByText(/changed.*refresh/i)).toBeInTheDocument();
  expect(await screen.findByText("Changed ERP")).toBeInTheDocument();
  expect(api.count(`PUT ${prefix}/apps/2`)).toBe(1);
});

it("shows an empty state instead of credentials when no apps exist", async () => {
  setup({ [`GET ${prefix}/apps`]: () => json(200, { items: [] }) });
  renderAt("/sync/apps");
  expect(await screen.findByText("No integration apps yet.")).toBeInTheDocument();
  expectNoStoredSecret();
});

it("shows a localized error without leaking credentials on a failed app request", async () => {
  setup({ [`GET ${prefix}/apps`]: () => json(503, { code: "integration_unavailable" }) });
  renderAt("/sync/apps");
  expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily unavailable/);
  expect(screen.queryByText(app.app_secret)).toBeNull();
});

it("shows loading feedback while the app request is pending", async () => {
  setup({ [`GET ${prefix}/apps`]: () => new Promise<Response>(() => {}) });
  renderAt("/sync/apps");
  expect(await screen.findByRole("status", { name: "Loading apps" })).toBeInTheDocument();
  expect(screen.queryByText(app.app_secret)).toBeNull();
});
