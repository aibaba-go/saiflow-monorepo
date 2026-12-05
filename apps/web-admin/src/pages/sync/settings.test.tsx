import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const queryPath = "/api/v1/admin/integration/settings/runtime";
const syncPath = "/api/v1/admin/sync/settings/runtime";
const sync = { enabled: true, poll_seconds: 5, max_retries: 8, retry_first_seconds: 10, retry_max_seconds: 7200, job_timeout_seconds: 30, statement_timeout_seconds: 10, backfill_max_days: 31, backfill_max_jobs: 10000, revision: 2, updated_by_admin_id: 1 };
const runtime = { query_timeout_seconds: 12, default_page_size: 100, max_page_size: 500, max_child_rows_per_document: 1000, max_response_bytes: 5000000, pool_max_per_target: 5, pool_wait_seconds: 2, log_retention_days: 30, revision: 3, updated_by_admin_id: 1 };
const limits = {
  query_timeout_seconds: { min: 1, max: 60, default: 10 }, default_page_size: { min: 1, max: 500, default: 100 },
  max_page_size: { min: 1, max: 500, default: 500 }, max_child_rows_per_document: { min: 1, max: 10000, default: 1000 },
  max_response_bytes: { min: 100000, max: 20000000, default: 5000000 }, pool_max_per_target: { min: 1, max: 20, default: 5 },
  pool_wait_seconds: { min: 1, max: 10, default: 2 }, log_retention_days: { min: 1, max: 3650, default: 30 },
};
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({ [`GET ${syncPath}`]: () => json(200, sync), [`GET ${queryPath}`]: () => json(200, { ...runtime, limits }), ...extra });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

it("shows independent query limits, current values, ranges and explanations", async () => {
  setup(); renderAt("/sync/settings");
  const section = await screen.findByRole("region", { name: "Query runtime settings" });
  await within(section).findByLabelText("Query timeout (seconds)");
  expect(within(section).getByLabelText("Query timeout (seconds)")).toHaveValue("12");
  expect(section).toHaveTextContent("1–60"); expect(section).toHaveTextContent(/complete child/);
  expect(within(section).getByLabelText("Log retention (days)")).toHaveValue("30");
  expect(screen.getByLabelText("Poll interval (seconds)")).toHaveValue("5");
});

it("saves query values with revision but without response-only limits or writer settings", async () => {
  const api = setup({ [`PUT ${queryPath}`]: () => json(200, { ...runtime, query_timeout_seconds: 15, revision: 4, limits }) });
  renderAt("/sync/settings");
  const section = await screen.findByRole("region", { name: "Query runtime settings" });
  await within(section).findByLabelText("Query timeout (seconds)");
  await userEvent.clear(within(section).getByLabelText("Query timeout (seconds)"));
  await userEvent.type(within(section).getByLabelText("Query timeout (seconds)"), "15");
  await userEvent.click(within(section).getByRole("button", { name: "Save query settings" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`PUT ${queryPath}`)).toBe(1));
  expect(await api.bodies(`PUT ${queryPath}`)).toEqual([{ ...runtime, query_timeout_seconds: 15 }]);
  expect(api.count(`PUT ${syncPath}`)).toBe(0);
});

it("restores server-declared query defaults locally without writing until confirmation", async () => {
  const api = setup(); renderAt("/sync/settings");
  const section = await screen.findByRole("region", { name: "Query runtime settings" });
  await within(section).findByLabelText("Query timeout (seconds)");
  await userEvent.click(within(section).getByRole("button", { name: "Restore query defaults" }));
  expect(within(section).getByLabelText("Query timeout (seconds)")).toHaveValue("10");
  expect(api.count(`PUT ${queryPath}`)).toBe(0);
});

it("locates server validation failures on the affected query field and preserves input", async () => {
  setup({ [`PUT ${queryPath}`]: () => json(422, { code: "integration_runtime_invalid", fields: ["default_page_size"] }) });
  renderAt("/sync/settings");
  const section = await screen.findByRole("region", { name: "Query runtime settings" });
  await within(section).findByLabelText("Query timeout (seconds)");
  await userEvent.click(within(section).getByRole("button", { name: "Save query settings" }));
  await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  expect(await within(section).findByRole("alert")).toHaveTextContent(/query runtime/i);
  expect(within(section).getByLabelText("Default page size").closest(".ant-form-item")).toHaveClass("ant-form-item-has-error");
  expect(within(section).getByLabelText("Default page size")).toHaveValue("100");
});

it("refreshes query settings after a revision conflict without retrying", async () => {
  let conflict = false;
  const api = setup({ [`GET ${queryPath}`]: () => json(200, { ...runtime, query_timeout_seconds: conflict ? 20 : 12, revision: conflict ? 4 : 3, limits }), [`PUT ${queryPath}`]: () => { conflict = true; return json(409, { code: "sync_revision_conflict" }); } });
  renderAt("/sync/settings"); const section = await screen.findByRole("region", { name: "Query runtime settings" });
  await within(section).findByLabelText("Query timeout (seconds)");
  await userEvent.click(within(section).getByRole("button", { name: "Save query settings" })); await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(screen.getByLabelText("Query timeout (seconds)")).toHaveValue("20"));
  expect(await screen.findByRole("alert")).toHaveTextContent(/changed/);
  expect(api.count(`PUT ${queryPath}`)).toBe(1);
});

it("keeps existing sync-runtime save behavior isolated", async () => {
  const api = setup({ [`PUT ${syncPath}`]: () => json(200, { ...sync, poll_seconds: 6, revision: 3 }) });
  renderAt("/sync/settings"); const poll = await screen.findByLabelText("Poll interval (seconds)");
  await userEvent.clear(poll); await userEvent.type(poll, "6");
  await userEvent.click(screen.getByRole("button", { name: "Save" })); await userEvent.click(await screen.findByRole("button", { name: "OK" }));
  await waitFor(() => expect(api.count(`PUT ${syncPath}`)).toBe(1));
  expect(await api.bodies(`PUT ${syncPath}`)).toEqual([{ ...sync, poll_seconds: 6 }]);
  expect(api.count(`PUT ${queryPath}`)).toBe(0);
});
