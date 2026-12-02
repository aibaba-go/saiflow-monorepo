import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/sync";
const target = { id: 1, name: "PO output", status: "ENABLED" };
const rule = { id: 7, name: "PO header and lines", description: "Approved orders", target_id: 1, template_id: 3, tenant_id: 9, status: "ACTIVE", version: 2, revision: 4, config: { steps: [] }, step_count: 2, failed_count: 3, last_success_at: "2026-11-01T00:00:00Z", last_failure_at: "2026-11-02T00:00:00Z", created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-02T00:00:00Z", created_by_admin_id: 1, updated_by_admin_id: 1 };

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

it("lists rule target, template, tenant, steps, status, version and success/failure statistics", async () => {
  setup(); renderAt("/sync/rules");
  const row = (await screen.findByText("PO header and lines")).closest("tr")!;
  expect(await within(row).findByText("PO output")).toBeInTheDocument();
  expect(await within(row).findByText("Purchase Order")).toBeInTheDocument();
  expect(within(row).getByText("Tenant #9")).toBeInTheDocument();
  expect(within(row).getByText("2 steps")).toBeInTheDocument();
  expect(within(row).getByText("Active")).toBeInTheDocument();
  expect(within(row).getByText("v2")).toBeInTheDocument();
  expect(within(row).getByText("2026-11-01 07:00")).toBeInTheDocument();
  expect(within(row).getByText("2026-11-02 07:00")).toBeInTheDocument();
  expect(within(row).getByText("3")).toBeInTheDocument();
});

it("pause, resume and disable submit the latest revision", async () => {
  let current = { ...rule };
  const api = setup({
    [`GET ${prefix}/rules`]: () => json(200, { items: [current] }),
    [`POST ${prefix}/rules/7/status`]: async request => { const body = await request.json(); current = { ...current, status: body.status, revision: current.revision + 1 }; return json(200, current); },
  });
  renderAt("/sync/rules");
  for (const label of ["Pause", "Resume", "Disable"]) {
    await userEvent.click(await screen.findByRole("button", { name: label }));
    await userEvent.click(await screen.findByRole("button", { name: "OK" }));
    await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/status`)).toBe(["Pause", "Resume", "Disable"].indexOf(label) + 1));
    await waitFor(() => expect(screen.getByText(label === "Pause" ? "Paused" : label === "Resume" ? "Active" : "Disabled")).toBeInTheDocument());
  }
  expect(await api.bodies(`POST ${prefix}/rules/7/status`)).toEqual([{ status: "PAUSED", revision: 4 }, { status: "ACTIVE", revision: 5 }, { status: "DISABLED", revision: 6 }]);
});

it("copy can select another target without changing the original", async () => {
  const api = setup({ [`POST ${prefix}/rules/7/copy`]: () => json(201, { ...rule, id: 8 }) });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Copy" }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.clear(within(dialog).getByLabelText("Name"));
  await userEvent.type(within(dialog).getByLabelText("Name"), "Another PO");
  await userEvent.click(within(dialog).getByRole("combobox", { name: "Sync target" }));
  await userEvent.click(await screen.findByText("Other output"));
  await userEvent.click(within(dialog).getByRole("button", { name: "Create copy" }));
  await waitFor(() => expect(api.count(`POST ${prefix}/rules/7/copy`)).toBe(1));
  expect(await api.bodies(`POST ${prefix}/rules/7/copy`)).toEqual([{ name: "Another PO", target_id: 2 }]);
  expect(screen.getByText("PO header and lines")).toBeInTheDocument();
});

it("backfill displays the configured day limit and preserves dates on server rejection", async () => {
  const api = setup({ [`POST ${prefix}/rules/7/backfill`]: () => json(422, { code: "sync_backfill_too_large" }) });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Backfill" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByText(/31 days.*Bangkok/)).toBeInTheDocument();
  await userEvent.type(within(dialog).getByLabelText("Start date"), "2026-11-01");
  await userEvent.type(within(dialog).getByLabelText("End date"), "2026-12-10");
  await userEvent.click(within(dialog).getByRole("button", { name: "Register backfill" }));
  expect(await within(dialog).findByText(/exceeds the configured maximum/)).toBeInTheDocument();
  expect(within(dialog).getByLabelText("End date")).toHaveValue("2026-12-10");
  expect(await api.bodies(`POST ${prefix}/rules/7/backfill`)).toEqual([{ date_from: "2026-11-01", date_to: "2026-12-10" }]);
});

it("shows immutable version history without edit controls", async () => {
  setup({ [`GET ${prefix}/rules/7/versions`]: () => json(200, { items: [{ version: 1, config: { steps: [{ key: "original" }] }, created_by_admin_id: 1, created_at: "2026-11-01T00:00:00Z" }] }) });
  renderAt("/sync/rules");
  await userEvent.click(await screen.findByRole("button", { name: "Versions" }));
  const dialog = await screen.findByRole("dialog");
  expect(await within(dialog).findByText("v1")).toBeInTheDocument();
  expect(within(dialog).getByText(/original/)).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Save" })).toBeNull();
});
