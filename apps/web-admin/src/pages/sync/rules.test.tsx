import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it, vi } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/sync";
const target = { id: 1, name: "PO output", status: "ENABLED" };
const rule = { id: 7, name: "PO header and lines", description: "Approved orders", target_id: 1, template_id: 3, tenant_id: 9, tenant: { tenant_id: 9, kind: "organization", name: "Siam Parts", email: null }, status: "ACTIVE", api_published: false, rule_code: null, version: 2, revision: 4, config: { steps: [] }, step_count: 2, failed_count: 3, last_success_at: "2026-11-01T00:00:00Z", last_failure_at: "2026-11-02T00:00:00Z", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-02T00:00:00Z", created_by_admin_id: 1, updated_by_admin_id: 1 };

function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({
    [`GET ${prefix}/rules`]: () => json(200, { items: [rule] }),
    [`GET ${prefix}/targets`]: () => json(200, { items: [target, { ...target, id: 2, name: "Other output" }] }),
    "GET /api/v1/admin/templates": () => json(200, { items: [{ id: 3, name: "Purchase Order", tenant_id: null }] }),
    [`GET ${prefix}/settings/runtime`]: () => json(200, { backfill_max_days: 31 }),
    ...extra,
  });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

async function chooseAction(name: string) {
  await userEvent.click(await screen.findByRole("button", { name: "More" }));
  await userEvent.click(await screen.findByRole("menuitem", { name }));
}

it("lists rule target, template, tenant, steps, status, version and success/failure statistics", async () => {
  setup(); renderAt("/sync/rules");
  const row = (await screen.findByText("PO header and lines")).closest("tr")!;
  expect(await within(row).findByText("PO output")).toBeInTheDocument();
  expect(await within(row).findByText("Purchase Order")).toBeInTheDocument();
  expect(within(row).getByText("Organization · Siam Parts")).toBeInTheDocument();
  expect(within(row).getByText("2 steps")).toBeInTheDocument();
  expect(within(row).getByText("Active")).toBeInTheDocument();
  expect(within(row).getByText("v2")).toBeInTheDocument();
  expect(within(row).getByText("2026-11-01 07:00")).toBeInTheDocument();
  expect(within(row).getByText("2026-11-02 07:00")).toBeInTheDocument();
  expect(within(row).getByText("3")).toBeInTheDocument();
});

it.each([
  { name: "pause then resume", status: "ACTIVE", revision: 4, actions: ["Pause", "Resume"], expected: [{ status: "PAUSED", revision: 4 }, { status: "ACTIVE", revision: 5 }] },
  { name: "resume then disable", status: "PAUSED", revision: 5, actions: ["Resume", "Disable"], expected: [{ status: "ACTIVE", revision: 5 }, { status: "DISABLED", revision: 6 }] },
])("$name submit the latest revision", async ({ status, revision, actions, expected }) => {
  let current = { ...rule, status, revision };
  const api = setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: [current] }),
    [`POST ${prefix}/rules/7/status`]: async request => { const body = await request.json(); current = { ...current, status: body.status, revision: current.revision + 1 }; return json(200, current); },
  });
  renderAt("/sync/rules");
  for (const label of actions) {
    await chooseAction(label);
    await userEvent.click(await screen.findByRole("button", { name: "OK" }));
    await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/status`)).toBe(actions.indexOf(label) + 1));
    await waitFor(() => expect(screen.getByText(label === "Pause" ? "Paused" : label === "Resume" ? "Active" : "Disabled")).toBeInTheDocument());
  }
  expect(await api.bodies(`POST ${prefix}/rules/7/status`)).toEqual(expected);
});

it("copy can select another target without changing the original", async () => {
  const api = setup({ [`POST ${prefix}/rules/7/copy`]: () => json(201, { ...rule, id: 8 }) });
  renderAt("/sync/rules");
  await chooseAction("Copy");
  const dialog = await screen.findByRole("dialog");
  await userEvent.clear(within(dialog).getByLabelText("Name"));
  await userEvent.type(within(dialog).getByLabelText("Name"), "Another PO");
  await userEvent.click(within(dialog).getByRole("combobox", { name: "Sync target" }));
  await userEvent.click(await screen.findByText("Other output"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/copy`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules/7/copy`)).toEqual([{ name: "Another PO", target_id: 2, tenant_id: 9 }]);
  expect(screen.getByText("PO header and lines")).toBeInTheDocument();
});

it("all-tenant rules display All tenants", async () => {
  setup({ [`GET ${prefix}/rules`]: () => json(200, { items: [{ ...rule, tenant_id: null, tenant: null }] }) });
  renderAt("/sync/rules");
  const row = (await screen.findByText(rule.name)).closest("tr")!;
  expect(within(row).getByText("All tenants")).toBeInTheDocument();
});

it.each([true, false])("delete uses the current revision and refreshes the list (deleted=%s, AC-FR-ENTRY-010-12/13)", async deleted => {
  let removed = false;
  const api = setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: removed ? deleted ? [] : [{ ...rule, status: "DELETING", revision: 5 }] : [rule] }),
    [`DELETE ${prefix}/rules/7`]: request => {
      expect(new URL(request.url).searchParams.get("revision")).toBe("4");
      removed = true;
      return json(200, { deleted, jobs: deleted ? 0 : 2 });
    },
  });
  renderAt("/sync/rules");
  await chooseAction("Delete");
  expect(await screen.findByRole("dialog")).toHaveTextContent(/sync records and versions.*jobs and results are not affected/i);
  await userEvent.click(screen.getByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`DELETE ${prefix}/rules/7`)).toBe(1));
  if (deleted) await waitFor(() => expect(screen.queryByText(rule.name)).not.toBeInTheDocument());
  else {
    expect(await screen.findByText("Deleting")).toBeInTheDocument();
    expect(await screen.findByText("Rule deletion is in progress. If cleanup fails, retry Delete.")).toBeInTheDocument();
  }
});

it("deleting rules allow only delete and include a status filter (AC-FR-ENTRY-010-16)", async () => {
  const api = setup({ [`GET ${prefix}/rules`]: () => json(200, { items: [{ ...rule, status: "DELETING" }] }) });
  renderAt("/sync/rules");
  const row = (await screen.findByText(rule.name)).closest("tr")!;
  expect(within(row).getByText("Deleting")).toBeInTheDocument();
  expect(within(row).getAllByRole("button").map(button => button.textContent)).toEqual(["Delete"]);
  expect(within(row).queryByRole("link")).not.toBeInTheDocument();
  await userEvent.click(screen.getByRole("combobox", { name: "Status" }));
  await userEvent.click(await screen.findByText("Deleting", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(api.calls.some(request => new URL(request.url).searchParams.get("status") === "DELETING")).toBe(true));
});

it("deleting rules disappear automatically after cleanup completes (FR-ENTRY-010)", async () => {
  vi.useFakeTimers({ toFake: ["setInterval", "clearInterval"] });
  try {
    let finished = false;
    setup({ [`GET ${prefix}/rules`]: () => json(200, { items: finished ? [] : [{ ...rule, status: "DELETING" }] }) });
    renderAt("/sync/rules");
    await screen.findByText("Deleting");
    finished = true;
    await act(async () => { vi.advanceTimersByTime(5000); });
    await waitFor(() => expect(screen.queryByText(rule.name)).not.toBeInTheDocument());
  } finally { vi.useRealTimers(); }
});

it("copy searches another tenant without changing the original (AC-FR-ENTRY-010-21)", async () => {
  const api = setup({
    "GET /api/v1/admin/templates/owners": () => json(200, { items: [{ tenant_id: 12, kind: "personal", name: "Somchai", email: "somchai@example.test" }] }),
    [`POST ${prefix}/rules/7/copy`]: () => json(201, { ...rule, id: 8 }),
  });
  renderAt("/sync/rules");
  await chooseAction("Copy");
  const dialog = await screen.findByRole("dialog");
  await userEvent.type(within(dialog).getByRole("combobox", { name: "Tenant" }), "Somchai");
  await userEvent.click(await screen.findByText("Personal · Somchai (somchai@example.test)"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/copy`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules/7/copy`)).toEqual([{ name: `${rule.name} (copy)`, target_id: 1, tenant_id: 12 }]);
  const row = screen.getByText(rule.name).closest("tr")!;
  expect(within(row).getByText("Organization · Siam Parts")).toBeInTheDocument();
});

it("copy explicitly switches the original tenant to all tenants (AC-FR-ENTRY-010-19/21)", async () => {
  const api = setup({ [`POST ${prefix}/rules/7/copy`]: () => json(201, { ...rule, id: 8 }) });
  renderAt("/sync/rules");
  await chooseAction("Copy");
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("radio", { name: "Specific tenant" })).toBeChecked();
  expect(within(dialog).getByText("Organization · Siam Parts")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("radio", { name: "All tenants" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/copy`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules/7/copy`)).toEqual([{ name: `${rule.name} (copy)`, target_id: 1, tenant_id: null }]);
});

it("copy blocks a specific tenant with no selection (FR-ENTRY-010)", async () => {
  const api = setup({ [`GET ${prefix}/rules`]: () => json(200, { items: [{ ...rule, tenant: null, tenant_id: null }] }) });
  renderAt("/sync/rules");
  await chooseAction("Copy");
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("radio", { name: "Specific tenant" }));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
  expect(await within(dialog).findByText("Select a tenant.")).toBeInTheDocument();
  expect(api.count(`POST ${prefix}/rules/7/copy`)).toBe(0);
});

it("backfill displays the configured day limit and preserves dates on server rejection", async () => {
  const api = setup({ [`POST ${prefix}/rules/7/backfill`]: () => json(422, { code: "sync_backfill_too_large" }) });
  renderAt("/sync/rules");
  await chooseAction("Backfill");
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/31 days.*Bangkok/)).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Start date"), "2026-11-01");
  await userEvent.type(within(dialog).getByLabelText("End date"), "2026-12-10");
  await userEvent.click(within(dialog).getByRole("button", { name: "Register backfill" }));
  expect(await within(dialog).findByText(/exceeds the configured maximum/)).toBeInTheDocument();
  expect(within(dialog).getByLabelText("End date")).toHaveValue("2026-12-10");
  expect(await api.bodies(`POST ${prefix}/rules/7/backfill`)).toEqual([{ date_from: "2026-11-01", date_to: "2026-12-10" }]);
});

it("publishes current stock and unpublishes without changing the code or sync status", async () => {
  let current = { ...rule, rule_code: null as string | null };
  const api = setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: [current] }),
    [`POST ${prefix}/rules/7/publish`]: async request => {
      const body = await request.json();
      current = { ...current, api_published: body.published, rule_code: "R_ABCDEFGH", revision: current.revision + 1 };
      return json(200, current);
    },
  });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent(/current stock/i);
  expect(dialog).toHaveTextContent(/not re-synchronize/i);
  expect(dialog).toHaveTextContent(/other rules.*same tenant/i);
  await userEvent.click(within(dialog).getByRole("button", { name: "Publish" }));
  await screen.findByText("R_ABCDEFGH");
  await userEvent.click(screen.getByRole("button", { name: "Unpublish" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/publish`)).toBe(2));
  expect(await api.bodies(`POST ${prefix}/rules/7/publish`)).toEqual([{ published: true, revision: 4 }, { published: false, revision: 5 }]);
  expect(screen.getByText("Active")).toBeInTheDocument();
  expect(screen.getByText("R_ABCDEFGH")).toBeInTheDocument();
  await screen.findByRole("button", { name: "Publish" });
});

it("refreshes stale rules on publication conflict without silently retrying", async () => {
  let conflicted = false;
  const api = setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: [{ ...rule, revision: conflicted ? 5 : 4, version: conflicted ? 3 : 2 }] }),
    [`POST ${prefix}/rules/7/publish`]: () => { conflicted = true; return json(409, { code: "sync_revision_conflict" }); },
  });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Publish" }));
  expect(await screen.findByText(/changed.*refresh/i)).toBeInTheDocument();
  expect(await screen.findByText("v3")).toBeInTheDocument();
  expect(api.count(`POST ${prefix}/rules/7/publish`)).toBe(1);
});

it.each([
  ["sync_target_unavailable", 422, /cannot connect to the sync target/i],
  ["integration_unavailable", 503, /sync target connection is temporarily unavailable/i],
])("explains a %s publication failure instead of a generic error", async (code, status, message) => {
  setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: [rule] }),
    [`POST ${prefix}/rules/7/publish`]: () => json(status, { code }),
  });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Publish" }));
  await userEvent.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Publish" }));
  expect(await screen.findByText(message)).toBeInTheDocument();
  expect(screen.queryByText(/something went wrong/i)).not.toBeInTheDocument();
});

it("shows immutable version history without edit controls", async () => {
  setup({ [`GET ${prefix}/rules/7/versions`]: () => json(200, { items: [{ version: 1, config: { steps: [{ key: "original" }] }, created_by_admin_id: 1, created_at: "2026-11-01T00:00:00Z" }] }) });
  renderAt("/sync/rules");
  await chooseAction("Versions");
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("v1")).toBeInTheDocument();
  expect(within(dialog).getByText(/original/)).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Save" })).toBeNull();
});
