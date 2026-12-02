import { screen, waitFor } from "@testing-library/react";
import { App } from "antd";
import { beforeEach, expect, it, vi } from "vitest";

import type { SyncConfig, SyncEvent } from "../../services/sync";
import { useLanguage } from "../../stores/language";
import { signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { DryRunPanel } from "./DryRunPanel";
import { SyncEventsPage } from "./SyncEventsPage";

const prefix = "/api/v1/admin/sync";
const draft: SyncConfig = { revoke: "DELETE", steps: [{ key: "header", name: "Header", mode: "FIELDS", table: "po_header", grain: { kind: "DOCUMENT" }, columns: [] }, { key: "lines", name: "Lines", mode: "SQL", table: "po_lines", grain: { kind: "LINE", table: "items.goods" }, columns: [] }] };
const event: SyncEvent = { id: 1, job_id: "job-1", tenant_id: 2, tenant_name: "PO Owner", target_id: 1, target_name: "PO output", rule_id: 7, rule_name: "PO rule", rule_version: 3, trigger: "CONFIRM", action: "WRITE", status: "FAILED", attempts: 9, next_attempt_at: "2026-11-01T00:00:00Z", step_rows: { header: { written: 1, deleted: 0 } }, duration_ms: 12, last_error: { step: "lines", column: "price", row_no: 2, sqlstate: "23502", message: "Price is required" }, note: null, created_at: "2026-11-01T00:00:00Z", finished_at: "2026-11-01T00:00:01Z" };
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({ [`GET ${prefix}/targets`]: () => json(200, { items: [{ id: 1, name: "PO output" }] }), [`GET ${prefix}/rules`]: () => json(200, { items: [{ id: 7, name: "PO rule" }] }), [`GET ${prefix}/events`]: () => json(200, { total: 1, items: [event] }), [`GET ${prefix}/templates/3/sample-jobs`]: () => json(200, { items: [{ job_id: "job-1", file_name: "PO.pdf", tenant_name: "PO Owner", official_at: "2026-11-01T00:00:00Z", template_version: 1 }] }), ...extra });
}
function render(ui: React.ReactNode) { return renderWithProviders(<App>{ui}</App>); }
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });
async function select(label: string, option: string) {
  await userEvent.click(screen.getByRole("combobox", { name: label }));
  await userEvent.click(await screen.findByText(option, { selector: ".ant-select-item-option-content" }));
}
async function previewByCondition() {
  await userEvent.click(await screen.findByRole("button", { name: "Delete by condition" }));
  await userEvent.type(screen.getByLabelText("Before date"), "2026-11-01");
  await userEvent.click(screen.getByRole("button", { name: "Preview deletion" }));
}

it("dry run shows step 1 wrote 1 row and step 2 wrote 2 rows (AC-FR-ENTRY-011-13)", async () => {
  const api = setup({ [`POST ${prefix}/rules/dry-run`]: () => json(200, { ok: true, error: null, steps: [{ key: "header", written: 1, deleted: 0, rows: [{ po_no: "PO-001" }], sql: null, params: null, views: null }, { key: "lines", written: 2, deleted: 2, rows: null, sql: "INSERT INTO po_lines SELECT * FROM src_items__goods", params: { "sys.job_id": "job-1" }, views: [{ name: "src_items__goods", columns: [{ name: "sku", type: "text", source: "sku" }], rows: [{ sku: "A" }, { sku: "B" }] }] }] }) });
  const success = vi.fn(); render(<DryRunPanel draft={draft} targetId={1} templateId={3} onLocate={vi.fn()} onSuccess={success} />);
  await select("Sample job", "PO.pdf · job-1");
  await userEvent.click(screen.getByRole("button", { name: "Run dry run" }));
  expect(await screen.findByText("Written: 1 · Deleted: 0")).toBeInTheDocument();
  expect(screen.getByText("Written: 2 · Deleted: 2")).toBeInTheDocument();
  expect(screen.getByText("PO-001")).toBeInTheDocument();
  expect(screen.getByText("INSERT INTO po_lines SELECT * FROM src_items__goods")).toBeInTheDocument();
  expect(screen.getByText("A")).toBeInTheDocument();
  expect(await api.bodies(`POST ${prefix}/rules/dry-run`)).toEqual([{ target_id: 1, template_id: 3, config: draft, job_id: "job-1" }]);
  expect(success).toHaveBeenCalledOnce();
});

it("dry run error locates the step (AC-FR-ENTRY-011-14)", async () => {
  setup({ [`POST ${prefix}/rules/dry-run`]: () => json(200, { ok: false, steps: [], error: event.last_error }) });
  const locate = vi.fn(); render(<DryRunPanel draft={draft} targetId={1} templateId={3} onLocate={locate} />);
  await select("Sample job", "PO.pdf · job-1"); await userEvent.click(screen.getByRole("button", { name: "Run dry run" }));
  expect(await screen.findByText(/Price is required/)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Jump to error" }));
  expect(locate).toHaveBeenCalledWith("steps[1]");
});

it("filters failed records of a rule and shows last error and rule version (AC-FR-ENTRY-011-09)", async () => {
  const api = setup(); render(<SyncEventsPage />);
  await select("Rule", "PO rule"); await select("Status", "Failed");
  await waitFor(() => expect(api.calls.some(request => new URL(request.url).searchParams.get("rule_id") === "7" && new URL(request.url).searchParams.get("status") === "FAILED")).toBe(true));
  expect(await screen.findByText("v3")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Details" }));
  const details = await screen.findByRole("dialog");
  expect(details).toHaveTextContent("price"); expect(details).toHaveTextContent("23502"); expect(details).toHaveTextContent("Price is required");
});

it("delete by filter shows 300 records / 300 jobs and the impact text, then progress (AC-FR-ENTRY-011-10)", async () => {
  const ids = Array.from({ length: 300 }, (_, index) => 901 + index);
  let polls = 0;
  const api = setup({ [`POST ${prefix}/events/delete`]: async request => (await request.json()).preview ? json(200, { records: 300, jobs: 300, targets: [{ id: 1, name: "PO output", jobs: 300 }] }) : json(202, { records: 300, jobs: 300, purge_event_ids: ids }), [`GET ${prefix}/events`]: request => {
    const selected = new URL(request.url).searchParams.getAll("ids");
    if (!selected.length) return json(200, { total: 1, items: [event] });
    polls++;
    const items = polls <= 3 ? selected.map(id => ({ ...event, id: Number(id), action: "PURGE", status: "PENDING", last_error: null })) : [];
    return json(200, { total: items.length, items });
  } });
  render(<SyncEventsPage />); await previewByCondition();
  expect(await screen.findByText(/Delete 300 records/)).toHaveTextContent("300 jobs");
  expect(screen.getByText(/SaiFlow results are not affected/)).toBeInTheDocument();
  expect(api.count(`POST ${prefix}/events/delete`)).toBe(1);
  await userEvent.click(screen.getByRole("button", { name: "Confirm deletion" }));
  expect(await screen.findByText(/Deleting target data/)).toBeInTheDocument();
  expect(await screen.findByText("Deletion completed", {}, { timeout: 7000 })).toBeInTheDocument();
  expect((await api.bodies(`POST ${prefix}/events/delete`))[1]).toEqual({ filter: { status: "FINISHED", before: "2026-11-01" }, preview: false });
  expect(api.calls.filter(request => new URL(request.url).searchParams.has("ids")).every(request => new URL(request.url).searchParams.getAll("ids").length <= 100)).toBe(true);
});

it("delete with a retrying record shows the 409 message (AC-FR-ENTRY-011-11)", async () => {
  setup({ [`POST ${prefix}/events/delete`]: () => json(409, { code: "sync_events_busy" }) });
  render(<SyncEventsPage />); await previewByCondition();
  expect(await screen.findByText(/This job and rule still have pending/)).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: "Confirm deletion" })).toBeNull();
});

it("a failed purge shows its reason and a retry-delete action (AC-FR-ENTRY-011-12)", async () => {
  const api = setup({ [`POST ${prefix}/events/delete`]: async request => (await request.json()).preview ? json(200, { records: 1, jobs: 1, targets: [{ id: 1, name: "PO output", jobs: 1 }] }) : json(202, { records: 1, jobs: 1, purge_event_ids: [501] }), [`GET ${prefix}/events`]: request => {
    const ids = new URL(request.url).searchParams.getAll("ids");
    const items = ids.includes("501") ? [{ ...event, id: 501, action: "PURGE", last_error: { step: "header", message: "Target unavailable" } }] : ids.length ? [] : [event];
    return json(200, { total: items.length, items });
  }, [`POST ${prefix}/events/retry`]: () => json(200, { retried: 1, event_ids: [502] }) });
  render(<SyncEventsPage />); await previewByCondition();
  await screen.findByText(/Delete 1 records/); await userEvent.click(screen.getByRole("button", { name: "Confirm deletion" }));
  expect(await screen.findByText("Target unavailable")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Retry deletion" }));
  expect(await screen.findByText("Deletion completed")).toBeInTheDocument();
  expect(await api.bodies(`POST ${prefix}/events/retry`)).toEqual([{ ids: [501] }]);
});

it("a progress network failure is never reported as successful deletion", async () => {
  setup({ [`POST ${prefix}/events/delete`]: async request => (await request.json()).preview ? json(200, { records: 1, jobs: 1, targets: [{ id: 1, name: "PO output", jobs: 1 }] }) : json(202, { records: 1, jobs: 1, purge_event_ids: [501] }), [`GET ${prefix}/events`]: request => new URL(request.url).searchParams.has("ids") ? Promise.reject(new TypeError("offline")) : json(200, { total: 1, items: [event] }) });
  render(<SyncEventsPage />); await previewByCondition(); await screen.findByText(/Delete 1 records/);
  await userEvent.click(screen.getByRole("button", { name: "Confirm deletion" }));
  expect(await screen.findByRole("button", { name: "Refresh progress" })).toBeInTheDocument();
  expect(screen.queryByText("Deletion completed")).toBeNull();
});
