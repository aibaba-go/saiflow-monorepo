import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/sync";
const defaults = { host: "postgres", port: 5432, database: "sync_po", schema: "public", username: "sync_writer", ssl_mode: "disable" };
const checkCodes = ["host", "not_business", "unique", "connect", "no_admin_role", "privileges", "no_business_access"];
const checks = { ok: true, items: checkCodes.map(code => ({ code, ok: true, detail: `${code} passed`, fix: null })), server_version: "18.7", current_user: "sync_writer" };
const target = { ...defaults, id: 1, name: "PO output", description: "", status: "ENABLED", revision: 1, password_configured: true, reader_username: "sync_reader", reader_configured: true, rule_count: 1, last_check: { ...checks, at: "2026-11-01T00:00:00Z" }, created_by_admin_id: 1, updated_by_admin_id: 1, created_at: "2026-11-01T00:00:00Z", updated_at: "2026-11-01T00:00:00Z" };
const runtime = { enabled: true, poll_seconds: 5, max_retries: 8, retry_first_seconds: 10, retry_max_seconds: 7200, job_timeout_seconds: 30, statement_timeout_seconds: 10, backfill_max_days: 31, backfill_max_jobs: 10000, revision: 0, updated_by_admin_id: null };

beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

async function addDefault() {
  await userEvent.click(await screen.findByRole("button", { name: "Add default target" }));
  return screen.findByRole("dialog");
}

it("adds a default target only after testing the unchanged connection (AC-FR-ENTRY-010-02)", async () => {
  const rows: typeof target[] = [];
  const api = signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: rows }),
    [`GET ${prefix}/targets/defaults`]: () => json(200, defaults),
    [`POST ${prefix}/targets/test`]: () => json(200, checks),
    [`POST ${prefix}/targets`]: () => { rows.push(target); return json(201, target); },
    [`GET ${prefix}/targets/1`]: () => json(200, target),
  });
  renderAt("/sync/targets");
  const dialog = await addDefault();
  expect(within(dialog).getByLabelText("Host")).toHaveValue("postgres");
  expect(within(dialog).getByLabelText("Database")).toHaveValue("sync_po");
  expect(within(dialog).getByLabelText("Username")).toHaveValue("sync_writer");
  const save = within(dialog).getByRole("button", { name: "Save" });
  expect(save).toBeDisabled();
  await userEvent.type(within(dialog).getByLabelText("Name"), "PO output");
  await userEvent.type(within(dialog).getByLabelText("Password"), "entered-secret");
  await userEvent.click(within(dialog).getByRole("button", { name: "Test connection" }));
  for (const code of checkCodes) expect(await within(dialog).findByText(`${code} passed`)).toBeInTheDocument();
  expect(save).toBeEnabled();
  await userEvent.clear(within(dialog).getByLabelText("Host"));
  await userEvent.type(within(dialog).getByLabelText("Host"), "changed-host");
  expect(save).toBeDisabled();
  await userEvent.click(within(dialog).getByRole("button", { name: "Test connection" }));
  await waitFor(() => expect(save).toBeEnabled());
  await userEvent.click(save);
  const row = (await screen.findByText("PO output")).closest("tr")!;
  expect(await api.bodies(`POST ${prefix}/targets`)).toEqual([expect.objectContaining({ name: "PO output", host: "changed-host", password: "entered-secret" })]);
  await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
  const edit = await screen.findByRole("dialog");
  expect(within(edit).getByLabelText("Password")).toHaveValue("");
  expect(within(edit).getByLabelText("Password")).toHaveAttribute("placeholder", "Set — leave blank to keep");
  expect(screen.queryByDisplayValue("entered-secret")).toBeNull();
});

it("displays each failed connection check and actionable fix (AC-FR-ENTRY-010-04)", async () => {
  signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [] }),
    [`GET ${prefix}/targets/defaults`]: () => json(200, defaults),
    [`POST ${prefix}/targets/test`]: () => json(422, { code: "sync_target_check_failed", details: { ok: false, items: [{ code: "business_connect", ok: false, detail: "Writer can connect to business database", fix: "REVOKE CONNECT ON DATABASE saiflow FROM sync_writer" }] } }),
  });
  renderAt("/sync/targets");
  const dialog = await addDefault();
  await userEvent.type(within(dialog).getByLabelText("Name"), "PO output");
  await userEvent.type(within(dialog).getByLabelText("Password"), "entered-secret");
  await userEvent.click(within(dialog).getByRole("button", { name: "Test connection" }));
  expect(await within(dialog).findByText("Writer can connect to business database")).toBeInTheDocument();
  expect(within(dialog).getByText("REVOKE CONNECT ON DATABASE saiflow FROM sync_writer")).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Save" })).toBeDisabled();
});

it("explains referenced-target deletion without losing the target", async () => {
  const api = signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [target] }),
    [`DELETE ${prefix}/targets/1`]: () => json(409, { code: "sync_target_in_use", details: { rules: [{ id: 1, name: "PO header and lines" }] } }),
  });
  renderAt("/sync/targets");
  const row = (await screen.findByText("PO output")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: "Delete" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  expect(await screen.findByText(/PO header and lines/)).toBeInTheDocument();
  expect(screen.getByText("PO output")).toBeInTheDocument();
  expect(api.count(`DELETE ${prefix}/targets/1`)).toBe(1);
});

it("keeps a referenced target's location fixed while allowing credential maintenance", async () => {
  const api = signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [target] }),
    [`GET ${prefix}/targets/1`]: () => json(200, target),
    [`POST ${prefix}/targets/test`]: () => json(200, checks),
    [`PUT ${prefix}/targets/1`]: () => json(200, { ...target, name: "Renamed" }),
  });
  renderAt("/sync/targets");
  const row = (await screen.findByText("PO output")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  for (const name of ["Host", "Port", "Database", "Schema"]) expect(within(dialog).getByLabelText(name)).toBeDisabled();
  expect(within(dialog).getByLabelText("Username")).toBeEnabled();
  expect(within(dialog).getByLabelText("Password")).toBeEnabled();
  expect(within(dialog).getByText(/add a new target and copy the rule/i)).toBeInTheDocument();
  await userEvent.clear(within(dialog).getByLabelText("Name"));
  await userEvent.type(within(dialog).getByLabelText("Name"), "Renamed");
  await userEvent.click(within(dialog).getByRole("button", { name: "Test connection" }));
  await waitFor(() => expect(within(dialog).getByRole("button", { name: "Save" })).toBeEnabled());
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  expect(await api.bodies(`PUT ${prefix}/targets/1`)).toEqual([expect.objectContaining({ name: "Renamed", host: "postgres", port: 5432, database: "sync_po", schema: "public", password: "" })]);
});

it("keeps an unused target's location editable", async () => {
  const unused = { ...target, rule_count: 0 };
  signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [unused] }),
    [`GET ${prefix}/targets/1`]: () => json(200, unused),
  });
  renderAt("/sync/targets");
  const row = (await screen.findByText("PO output")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  for (const name of ["Host", "Port", "Database", "Schema"]) expect(within(dialog).getByLabelText(name)).toBeEnabled();
  expect(within(dialog).queryByText(/add a new target and copy the rule/i)).toBeNull();
});

it("empty state offers a default target and deployment instructions", async () => {
  signedIn({ [`GET ${prefix}/targets`]: () => json(200, { items: [] }) });
  renderAt("/sync/targets");
  expect(await screen.findByRole("button", { name: "Add default target" })).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Deployment instructions" })).toHaveAttribute("href", expect.stringContaining("/docs/deployment/README.md"));
  expect(screen.getByText("No sync targets yet. Target tables must be pre-created by an operator or DBA.")).toBeInTheDocument();
});

it("sends independent reader credentials, retains a blank reader password and displays skipped checks", async () => {
  const api = signedIn({
    [`GET ${prefix}/targets`]: () => json(200, { items: [target] }),
    [`GET ${prefix}/targets/1`]: () => json(200, target),
    [`POST ${prefix}/targets/test`]: () => json(200, { ...checks, items: [...checks.items,
      { code: "reader_readonly", ok: true, skipped: false, detail: "Reader rejects writes and DDL", fix: null },
      { code: "reader_optional", ok: true, skipped: true, detail: "Optional reader probe skipped", fix: null },
    ] }),
    [`PUT ${prefix}/targets/1`]: () => json(200, target),
  });
  renderAt("/sync/targets");
  await userEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByLabelText("Reader username")).toHaveValue("sync_reader");
  expect(within(dialog).getByLabelText("Reader password")).toHaveValue("");
  expect(within(dialog).getByLabelText("Reader password")).toHaveAttribute("placeholder", "Set — leave blank to keep");
  await userEvent.click(within(dialog).getByRole("button", { name: "Test connection" }));
  expect(await within(dialog).findByText("Reader rejects writes and DDL")).toBeInTheDocument();
  expect(within(dialog).getByText("Skipped")).toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("button", { name: "Save" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/targets/1`)).toBe(1));
  expect(await api.bodies(`PUT ${prefix}/targets/1`)).toEqual([expect.objectContaining({ reader_username: "sync_reader", reader_password: "", revision: 1 })]);
});

it("runtime settings keep invalid drafts, show defaults and restore locally (AC-FR-ENTRY-010-06)", async () => {
  const api = signedIn({
    [`GET ${prefix}/settings/runtime`]: () => json(200, runtime),
    [`PUT ${prefix}/settings/runtime`]: () => json(422, { code: "sync_runtime_invalid", fields: ["statement_timeout_seconds", "job_timeout_seconds"] }),
  });
  renderAt("/sync/settings");
  const timeout = await screen.findByLabelText("Statement timeout (seconds)");
  expect(timeout).toHaveValue("10");
  expect(screen.getByText(/1–60.*default: 10/)).toBeInTheDocument();
  await userEvent.clear(timeout);
  await userEvent.type(timeout, "40");
  await userEvent.click(screen.getByRole("button", { name: "Save" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`PUT ${prefix}/settings/runtime`)).toBe(1));
  expect(timeout).toHaveValue("40");
  expect(await screen.findByText(/must not exceed/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Restore defaults" }));
  expect(timeout).toHaveValue("10");
  expect(api.count(`PUT ${prefix}/settings/runtime`)).toBe(1);
});
