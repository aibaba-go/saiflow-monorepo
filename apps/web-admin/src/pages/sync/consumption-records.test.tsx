import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const path = "/api/v1/admin/integration/consumptions";
const record = {
  id: "00000000-0000-4000-8000-000000000001", app_id: 2, app_name: "ERP", tenant_id: "9", tenant_name: "Siam Parts",
  rule_code: "R_ABCDEFGH", rule_name: "Orders", document_id: "a".repeat(64), version: "b".repeat(64), status: "RETRY_PENDING",
  retry_count: 1, retry_limit: 3, revision: 4, error_code: "CLIENT_PROCESSING_FAILED", note_code: "NONE",
  first_issued_at: "2026-12-01T00:00:00Z", last_issued_at: "2026-12-01T01:00:00Z", last_reported_at: "2026-12-01T02:00:00Z", updated_at: "2026-12-01T02:00:00Z",
};
const detail = { record, changes: [], change_total: 0, change_page: 1, current_version: true, checked_at: "2026-12-01T03:00:00Z", chain_check: { valid: true, scope: "page_and_boundaries" } };
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({
    [`GET ${path}`]: () => json(200, { items: [record], total: 101, page: 1, page_size: 50 }),
    [`GET ${path}/${record.id}`]: () => json(200, detail),
    ...extra,
  });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

it("shows scoped versions and preserves the business-data boundary", async () => {
  const api = setup();
  renderAt(`/sync/consumptions?appId=2&tenantId=9&ruleCode=R_ABCDEFGH&documentId=${record.document_id}&version=${record.version}&status=RETRY_PENDING`);
  const row = (await screen.findByText("Siam Parts")).closest("tr")!;
  expect(row).toHaveTextContent("1 / 3"); expect(row).toHaveTextContent(record.version);
  expect(row).toHaveTextContent("2026-12-01 09:00");
  const params = new URL(api.calls.find(r => new URL(r.url).pathname === path)!.url).searchParams;
  expect(Object.fromEntries(params)).toMatchObject({ app_id: "2", tenant_id: "9", rule_code: "R_ABCDEFGH", document_id: record.document_id, version: record.version, status: "RETRY_PENDING", page: "1" });
  await userEvent.click(within(row).getByRole("button", { name: "Details" }));
  const drawer = await screen.findByRole("dialog");
  expect(await within(drawer).findByText("Current version")).toBeInTheDocument();
  expect(drawer).toHaveTextContent(/only processing records.*business data/i);
  expect(drawer).toHaveTextContent(/page and adjacent boundaries/i);
  expect(drawer).toHaveTextContent("Last reported");
  expect(drawer).toHaveTextContent("2026-12-01 10:00");
  expect(screen.queryByText(/appSecret|identity_cipher/)).toBeNull();
});

it("cancel delete sends no request; confirmed delete refreshes", async () => {
  let deleted = false;
  const api = setup({ [`GET ${path}`]: () => json(200, { items: [{ ...record, status: deleted ? "DELETED" : record.status }], total: 1, page: 1, page_size: 50 }), [`POST ${path}/${record.id}/delete`]: () => { deleted = true; return json(200, { ...record, status: "DELETED", revision: 5 }); } });
  renderAt("/sync/consumptions");
  await userEvent.click(await screen.findByRole("button", { name: "Delete" }));
  expect(await screen.findByText(/suppress only this app.*version/i)).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
  expect(api.count(`POST ${path}/${record.id}/delete`)).toBe(0);
  await userEvent.click(screen.getByRole("button", { name: "Delete" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`POST ${path}/${record.id}/delete`)).toBe(1));
  expect(await api.bodies(`POST ${path}/${record.id}/delete`)).toEqual([{ revision: 4 }]);
  expect(await screen.findByText("Deleted", { selector: ".ant-tag" })).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /restore|reset/i })).toBeNull();
});

it("saves a controlled note without reporting failure", async () => {
  const api = setup({ [`PUT ${path}/${record.id}`]: () => json(200, { ...record, note_code: "MANUAL_CHECK_COMPLETED", revision: 5 }) });
  renderAt("/sync/consumptions");
  await userEvent.click(await screen.findByRole("button", { name: "Details" }));
  const drawer = await screen.findByRole("dialog");
  await userEvent.click(await within(drawer).findByRole("combobox", { name: "Review note" }));
  await userEvent.click(await screen.findByText("Manual check completed", { selector: ".ant-select-item-option-content" }));
  await userEvent.click(within(drawer).getByRole("button", { name: "Save note" }));
  await waitFor(() => expect(api.count(`PUT ${path}/${record.id}`)).toBe(1));
  expect(await api.bodies(`PUT ${path}/${record.id}`)).toEqual([{ revision: 4, note_code: "MANUAL_CHECK_COMPLETED" }]);
  expect(api.count(`POST ${path}/${record.id}/fail`)).toBe(0);
});

it("conflicting success refreshes without retrying the operation", async () => {
  const api = setup({ [`PUT ${path}/${record.id}`]: () => json(409, { code: "integration_state_conflict" }) });
  renderAt("/sync/consumptions");
  await userEvent.click(await screen.findByRole("button", { name: "Mark successful" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/changed.*refresh/i);
  await waitFor(() => expect(api.count(`GET ${path}`)).toBeGreaterThan(1));
  expect(api.count(`PUT ${path}/${record.id}`)).toBe(1);
});

it.each(["en", "zh"] as const)("shows pending, exhausted and deleted states in %s", async lang => {
  useLanguage.getState().setLang(lang);
  setup({ [`GET ${path}`]: () => json(200, { items: ["PENDING", "EXHAUSTED", "DELETED"].map((status, i) => ({ ...record, id: `${record.id.slice(0, -1)}${i + 1}`, status, app_name: status })), total: 3, page: 1, page_size: 50 }) });
  renderAt("/sync/consumptions");
  await screen.findByText("PENDING", { selector: "a" });
  const exhausted = screen.getByText("EXHAUSTED", { selector: "a" }).closest("tr")!;
  expect(within(exhausted).queryByRole("button", { name: lang === "en" ? "Report failure" : "标记失败" })).toBeNull();
  const deleted = screen.getByText("DELETED", { selector: "a" }).closest("tr")!;
  expect(within(deleted).queryByRole("button", { name: lang === "en" ? "Mark successful" : "标记成功" })).toBeNull();
  expect(screen.getByText(lang === "en" ? "Pending" : "待处理", { selector: ".ant-tag" })).toBeInTheDocument();
});

it.each(["empty", "error", "pending"])("shows %s feedback", async state => {
  setup({ [`GET ${path}`]: () => state === "pending" ? new Promise<Response>(() => {}) : state === "error" ? json(503, { code: "integration_unavailable" }) : json(200, { items: [], total: 0, page: 1, page_size: 50 }) });
  renderAt("/sync/consumptions");
  if (state === "pending") expect(await screen.findByRole("status", { name: "Loading processing records" })).toBeInTheDocument();
  else if (state === "error") expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily unavailable/i);
  else expect(await screen.findByText("No processing records found.")).toBeInTheDocument();
});
