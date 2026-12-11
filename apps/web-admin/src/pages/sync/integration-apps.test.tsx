import { act, screen, waitFor, within } from "@testing-library/react";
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
  description: "Stock consumer", rate_per_minute: 60, max_concurrency: 2, retry_limit: 3, previous_secret_expires_at: null,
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

it("retry limit is per app and applies to new records only", async () => {
  const api = setup({ [`PUT ${prefix}/apps/2`]: () => json(200, { ...app, retry_limit: 2 }) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByLabelText("Additional retries")).toHaveValue("3");
  expect(dialog).toHaveTextContent(/initial.*not counted.*new records/i);
  await userEvent.clear(within(dialog).getByLabelText("Additional retries"));
  await userEvent.type(within(dialog).getByLabelText("Additional retries"), "2");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save app" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/apps/2`)).toBe(1));
  expect((await api.bodies(`PUT ${prefix}/apps/2`))[0]).toMatchObject({ retry_limit: 2, revision: 3 });
});

it("generates all four operations with opaque report placeholders without calls", async () => {
  const api = setup(); renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByLabelText("Request example");
  for (const [operation, route] of [["Retry query", "retry-query"], ["Confirm success", "confirm"], ["Report failure", "fail"]]) {
    await userEvent.click(within(dialog).getByRole("combobox", { name: "Operation" }));
    await userEvent.click(await screen.findByText(operation!, { selector: ".ant-select-item-option-content" }));
    const text = within(dialog).getByLabelText("Request example").textContent!;
    expect(text).toContain(`POST /api/integration/v1/${route}`);
    const body = JSON.parse(text.split("\n\n")[1]!);
    expect(body).toMatchObject({ ruleCode: "R_ABCDEFGH", tenantId: "9" });
    if (route !== "retry-query") expect(body).toMatchObject({ recordId: "<recordId>", version: "<version>", attemptId: "<attemptId>" });
  }
  expect(api.calls.filter(r => r.method !== "GET")).toHaveLength(0);
  expectNoStoredSecret();
});

it.each(["en", "zh"] as const)("shows internal ID separately from authentication appid in %s (028-01)", async lang => {
  useLanguage.getState().setLang(lang);
  setup();
  renderAt("/sync/apps");
  const row = (await screen.findByText("ERP")).closest("tr")!;
  expect(screen.getByRole("columnheader", { name: lang === "en" ? "Internal ID" : "内部 ID" })).toBeInTheDocument();
  expect(within(row).getAllByRole("cell")[0]).toHaveTextContent(/^2$/);
  expect(row).toHaveTextContent("app_erp_complete");
  expect(row).toHaveTextContent("full-secret-not-masked");
  expect(within(row).getByRole("link", { name: lang === "en" ? "Call logs" : "调用记录" })).toHaveAttribute("href", "/sync/monitor?appId=2");
});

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
    name: "ERP", description: "Stock consumer", rate_per_minute: 120, max_concurrency: 4, retry_limit: 3, revision: 3,
    grants: [{ tenant_id: 9, rule_id: 7 }, { tenant_id: 12, rule_id: 8 }],
  }]);
  expectNoStoredSecret();
});

it.each(["-1", "101", "1.5"])("rejects an invalid additional retry limit %s before sending", async value => {
  const api = setup(); renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  const input = within(dialog).getByLabelText("Additional retries");
  await userEvent.clear(input); await userEvent.type(input, value);
  await userEvent.click(within(dialog).getByRole("button", { name: "Save app" }));
  expect(await within(dialog).findByText("0–100")).toBeInTheDocument();
  expect(api.count(`PUT ${prefix}/apps/2`)).toBe(0);
});

it("allows zero additional retries without changing another app", async () => {
  const api = setup({ [`PUT ${prefix}/apps/2`]: () => json(200, { ...app, retry_limit: 0 }) });
  renderAt("/sync/apps"); await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  const input = within(dialog).getByLabelText("Additional retries");
  await userEvent.clear(input); await userEvent.type(input, "0");
  await userEvent.click(within(dialog).getByRole("button", { name: "Save app" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/apps/2`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/apps/2`)).toEqual([expect.objectContaining({ retry_limit: 0 })]);
  expect(api.count(`PUT ${prefix}/apps/3`)).toBe(0);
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
  expect(await api.bodies(`POST ${prefix}/apps`)).toEqual([{ name: "New client", description: "", rate_per_minute: 60, max_concurrency: 2, retry_limit: 3, enabled: true, grants: [] }]);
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

it("generates and copies a current app request without querying (029-01/04)", async () => {
  const api = setup();
  const clipboard = vi.spyOn(navigator.clipboard, "writeText");
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  const example = await within(dialog).findByLabelText("Request example");
  expect(example).toHaveTextContent("appid: app_erp_complete");
  expect(example).toHaveTextContent("appSecret: full-secret-not-masked");
  expect(example.textContent!.split("\n\n")[0]).toBe("POST /api/integration/v1/query\nContent-Type: application/json\nappid: app_erp_complete\nappSecret: full-secret-not-masked");
  expect(JSON.parse(example.textContent!.split("\n\n")[1]!)).toEqual({ ruleCode: "R_ABCDEFGH", tenantId: "9", page: 1, pageSize: 100 });
  expect(within(dialog).getByRole("alert")).toHaveTextContent(/secret.*not.*public/i);
  await userEvent.click(within(dialog).getByRole("button", { name: "Copy request example" }));
  expect(clipboard).toHaveBeenCalledWith(example.textContent);
  expect(await screen.findByText("Copied")).toBeInTheDocument();
  expect(api.count(`GET ${prefix}/apps/2`)).toBe(1);
  expect(api.calls.filter(r => r.method !== "GET")).toHaveLength(0);
  expect(api.count("POST /api/integration/v1/query")).toBe(0);
  expectNoStoredSecret();
});

it("switches only complete grant pairs including the same rule for two tenants (029-02)", async () => {
  const api = setup({ [`GET ${prefix}/apps/2`]: () => json(200, { ...app, grants: [
    ...app.grants,
    { ...app.grants[0], tenant_id: 12, tenant: otherTenant },
    { tenant_id: 12, rule_id: 8, rule_code: "R_INVOICEA", rule_name: "Invoices", tenant: otherTenant },
  ] }) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByLabelText("Request example");
  const select = within(dialog).getByRole("combobox", { name: "Grant pair" });
  for (const [label, ruleCode] of [["Orders · R_ABCDEFGH", "R_ABCDEFGH"], ["Invoices · R_INVOICEA", "R_INVOICEA"]]) {
    await userEvent.click(select);
    const options = [...document.querySelectorAll<HTMLElement>(".ant-select-item-option-content")];
    const option = options.find(node => node.textContent?.includes("Somchai") && node.textContent.includes("12") && node.textContent.includes(label!))!;
    expect(options).toHaveLength(3);
    await userEvent.click(option);
    const text = within(dialog).getByLabelText("Request example").textContent!;
    expect(JSON.parse(text.split("\n\n")[1]!)).toEqual({ ruleCode, tenantId: "12", page: 1, pageSize: 100 });
    expect(text).toContain("appid: app_erp_complete\nappSecret: full-secret-not-masked");
  }
  expect(api.calls.filter(r => r.method !== "GET")).toHaveLength(0);
  expectNoStoredSecret();
});

it.each(["en", "zh"] as const)("shows an empty authorization explanation in %s (029-03)", async lang => {
  useLanguage.getState().setLang(lang);
  setup({ [`GET ${prefix}/apps/2`]: () => json(200, { ...app, grants: [] }) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: lang === "en" ? "Call example" : "调用示例" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText(lang === "en" ? "No grant pairs. Edit this app's grants before generating a request." : "此应用尚无授权对，请先编辑应用授权。" )).toBeInTheDocument();
  expect(within(dialog).queryByLabelText(lang === "en" ? "Request example" : "请求示例")).not.toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: /Copy request example|复制请求示例/ })).not.toBeInTheDocument();
});

it("hides list credentials while current app detail is pending (029-03)", async () => {
  setup({ [`GET ${prefix}/apps/2`]: () => new Promise<Response>(() => {}) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("status", { name: "Loading apps" })).toBeInTheDocument();
  expect(dialog).not.toHaveTextContent(app.app_secret);
  expect(within(dialog).queryByLabelText("Request example")).not.toBeInTheDocument();
});

it.each(["en", "zh"] as const)("shows a safe detail error and retries explicitly in %s (029-03)", async lang => {
  useLanguage.getState().setLang(lang);
  let failed = true;
  const api = setup({ [`GET ${prefix}/apps/2`]: () => failed ? json(503, { code: "integration_unavailable" }) : json(200, app) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: lang === "en" ? "Call example" : "调用示例" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByRole("alert")).toHaveTextContent(lang === "en" ? /temporarily unavailable/ : /暂不可用/);
  expect(dialog).not.toHaveTextContent(app.app_secret);
  expect(within(dialog).queryByLabelText("Request example")).not.toBeInTheDocument();
  failed = false;
  await userEvent.click(within(dialog).getByRole("button", { name: lang === "en" ? "Retry" : "重试" }));
  expect(await within(dialog).findByLabelText(lang === "en" ? "Request example" : "请求示例")).toHaveTextContent(app.app_secret);
  expect(api.count(`GET ${prefix}/apps/2`)).toBe(2);
});

it("reopens with the latest secret instead of stale list or detail credentials (029-05)", async () => {
  let current = { ...app, app_secret: "first-current-secret" };
  const api = setup({ [`GET ${prefix}/apps/2`]: () => json(200, current) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  let dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByLabelText("Request example")).toHaveTextContent("first-current-secret");
  await userEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
  current = { ...app, app_secret: "rotated-current-secret", revision: 4 };
  await userEvent.click(screen.getByRole("button", { name: "Call example" }));
  dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByLabelText("Request example")).toHaveTextContent("rotated-current-secret");
  expect(dialog).not.toHaveTextContent("first-current-secret");
  expect(dialog).not.toHaveTextContent(app.app_secret);
  expect(api.count(`GET ${prefix}/apps/2`)).toBe(2);
  expectNoStoredSecret("rotated-current-secret");
});

it("ignores another app's late detail after closing and switching (029-03/05)", async () => {
  let resolve!: (response: Response) => void;
  const late = new Promise<Response>(done => { resolve = done; });
  const other = { ...app, id: 3, name: "Other ERP", appid: "app_other", app_secret: "other-current-secret" };
  setup({
    [`GET ${prefix}/apps`]: () => json(200, { items: [app, other] }),
    [`GET ${prefix}/apps/2`]: () => late,
    [`GET ${prefix}/apps/3`]: () => json(200, other),
  });
  renderAt("/sync/apps");
  const firstRow = (await screen.findByText("ERP")).closest("tr")!;
  await userEvent.click(within(firstRow).getByRole("button", { name: "Call example" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Cancel" }));
  await userEvent.click(within(screen.getByText("Other ERP").closest("tr")!).getByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByLabelText("Request example")).toHaveTextContent("other-current-secret");
  await act(async () => { resolve(json(200, app)); await late; });
  expect(dialog).not.toHaveTextContent(app.app_secret);
  expect(within(dialog).getByLabelText("Request example")).toHaveTextContent("appid: app_other");
});

it("reports clipboard failure without querying (029-04)", async () => {
  const api = setup();
  vi.spyOn(navigator.clipboard, "writeText").mockRejectedValueOnce(new Error("blocked"));
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "Call example" }));
  const dialog = await screen.findByRole("dialog");
  await within(dialog).findByLabelText("Request example");
  await userEvent.click(within(dialog).getByRole("button", { name: "Copy request example" }));
  expect(await screen.findByText("Copy failed. Select and copy the text manually.")).toBeInTheDocument();
  expect(screen.queryByText("Copied")).not.toBeInTheDocument();
  expect(api.calls.filter(r => r.method !== "GET")).toHaveLength(0);
});

it("renders Chinese request text and special characters without HTML injection (029-05)", async () => {
  useLanguage.getState().setLang("zh");
  const secret = "secret-<script>alert(1)</script>-&-\"";
  setup({ [`GET ${prefix}/apps/2`]: () => json(200, { ...app, app_secret: secret }) });
  renderAt("/sync/apps");
  await userEvent.click(await screen.findByRole("button", { name: "调用示例" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByLabelText("请求示例")).toHaveTextContent(secret);
  expect(dialog.querySelector("script")).toBeNull();
  expect(within(dialog).getByRole("button", { name: "复制请求示例" })).toBeInTheDocument();
  expect(within(dialog).getByRole("alert")).toHaveTextContent(/密钥.*公开分享/);
  expectNoStoredSecret(secret);
});
