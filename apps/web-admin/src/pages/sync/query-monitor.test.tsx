import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const prefix = "/api/v1/admin/integration";
const monitor = {
  total: 100, success: 95, success_rate: 0.95, rate_limited: 3, p95_ms: 125,
  non_success_by_code: { integration_rate_limited: 3, integration_unavailable: 2 },
  trend: [{ bucket: "2026-12-01T00:00:00Z", total: 100, success: 95, rate_limited: 3, p95_ms: 125 }],
  by_app: [{ app_id: 2, app_name: "ERP", total: 100, success: 95, rate_limited: 3, p95_ms: 125 }],
  by_rule: [{ rule_code: "R_ABCDEFGH", rule_name: "Orders", total: 100, success: 95, rate_limited: 3, p95_ms: 125 }],
  health: {
    nodes: [{ replica: "query-1", alive: true, heartbeat_at: "2026-12-01T00:00:00Z", version: "v1", db_ok: true }, { replica: "query-2", alive: false, heartbeat_at: "2026-11-30T23:00:00Z", version: "v1", db_ok: false }],
    targets: [{ id: 1, name: "Sync PG", status: "ENABLED", reachable: false, checked_at: "2026-12-01T00:00:00Z" }],
    backlog: { count: 12, oldest_at: "2026-11-30T22:00:00Z", oldest_age_seconds: 7200 },
  },
};
const log = { id: 1, operation: "query", request_id: "req_test_001", created_at: "2026-12-01T00:00:00Z", replica: "query-1", app_id: 2, app_name: "ERP", tenant_id: 9, rule_code: "R_ABCDEFGH", time_from: null, page: 1, page_size: 100, item_count: 7, duration_ms: 123, status_code: 200, error_code: null };
function setup(extra: Parameters<typeof signedIn>[0] = {}) {
  return signedIn({ [`GET ${prefix}/monitor`]: () => json(200, monitor), [`GET ${prefix}/logs`]: () => json(200, { items: [log], total: 1 }), ...extra });
}
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

it("renders merged overview, trend, non-success and app/rule statistics from the API", async () => {
  const api = setup();
  renderAt("/sync/monitor");
  const overview = await screen.findByRole("region", { name: "Query overview" });
  expect(overview).toHaveTextContent("100"); expect(overview).toHaveTextContent("95.0%"); expect(overview).toHaveTextContent("125 ms"); expect(overview).toHaveTextContent("3");
  expect(within(screen.getByRole("region", { name: "Request trend" })).getByText("2026-12-01 07:00")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Non-success distribution" })).toHaveTextContent("integration_unavailable");
  expect(screen.getByRole("region", { name: "By app" })).toHaveTextContent("ERP");
  expect(screen.getByRole("region", { name: "By rule" })).toHaveTextContent("Orders");
  expect(api.count(`GET ${prefix}/apps`)).toBe(0);
});

it("labels all four HTTP operations without treating them as processing outcomes", async () => {
  setup({ [`GET ${prefix}/logs`]: () => json(200, { items: ["query", "retry_query", "confirm", "fail"].map((operation, i) => ({ ...log, id: i + 1, operation })), total: 4 }) });
  renderAt("/sync/monitor?appId=2");
  const calls = await screen.findByRole("region", { name: "Call logs" });
  for (const label of ["Ordinary query", "Retry query", "Confirm success", "Report failure"]) expect(await within(calls).findByText(label)).toBeInTheDocument();
  expect(within(screen.getByTestId("page-queryMonitor")).getByRole("link", { name: "Processing monitoring" })).toHaveAttribute("href", "/sync/consumption-monitor?appId=2");
  expect(await screen.findByRole("region", { name: "Query overview" })).toHaveTextContent("100");
});

it("shows replica health, target reachability and backlog independently of successful queries", async () => {
  setup(); renderAt("/sync/monitor");
  const health = await screen.findByRole("region", { name: "Service health" });
  expect(within(health).getByText("query-1").closest("tr")).toHaveTextContent("Alive");
  expect(within(health).getByText("query-2").closest("tr")).toHaveTextContent("Not alive");
  expect(within(health).getByText("Sync PG").closest("tr")).toHaveTextContent("Unreachable");
  expect(health).toHaveTextContent("12"); expect(health).toHaveTextContent("7200 s");
  expect(health).toHaveTextContent(/does not prove.*caught up/);
});

it("applies Bangkok date range to both aggregate and log endpoints", async () => {
  const api = setup(); renderAt("/sync/monitor");
  await screen.findByRole("region", { name: "Query overview" });
  fireEvent.change(screen.getByLabelText("From (Bangkok)"), { target: { value: "2026-12-01T00:00" } });
  fireEvent.change(screen.getByLabelText("To (Bangkok)"), { target: { value: "2026-12-02T00:00" } });
  await userEvent.click(screen.getByRole("button", { name: "Apply range" }));
  await waitFor(() => expect(api.calls.some(r => new URL(r.url).searchParams.get("from") === "2026-12-01T00:00+07:00")).toBe(true));
  const request = api.calls.filter(r => new URL(r.url).pathname === `${prefix}/logs`).at(-1)!;
  expect(new URL(request.url).searchParams.get("created_to")).toBe("2026-12-02T00:00+07:00");
});

it("filters call metadata by outcome and requestId and links to apps and rules", async () => {
  const api = setup(); renderAt("/sync/monitor?appId=2");
  const calls = await screen.findByRole("region", { name: "Call logs" });
  await within(calls).findByText("req_test_001");
  await userEvent.click(within(calls).getByRole("combobox", { name: "Outcome" }));
  await userEvent.click(await screen.findByText("Rate limited", { selector: ".ant-select-item-option-content" }));
  await userEvent.type(within(calls).getByRole("textbox", { name: "requestId" }), "req_test_001");
  await userEvent.click(within(calls).getByRole("button", { name: "Search logs" }));
  await waitFor(() => expect(api.calls.some(r => new URL(r.url).searchParams.get("request_id") === "req_test_001")).toBe(true));
  const params = new URL(api.calls.filter(r => new URL(r.url).pathname === `${prefix}/logs`).at(-1)!.url).searchParams;
  expect(params.get("outcome")).toBe("rate_limited"); expect(params.get("app_id")).toBe("2"); expect(params.get("page")).toBe("1");
  expect(within(calls).getByRole("link", { name: "ERP" })).toHaveAttribute("href", "/sync/apps?appId=2");
  expect(within(calls).getByRole("link", { name: "R_ABCDEFGH" })).toHaveAttribute("href", "/sync/rules?ruleCode=R_ABCDEFGH");
  expect(calls).toHaveTextContent("123 ms"); expect(calls).toHaveTextContent("req_test_001");
});

it("shows empty aggregates and call logs without inventing health results", async () => {
  setup({ [`GET ${prefix}/monitor`]: () => json(200, { ...monitor, total: 0, success: 0, success_rate: 0, rate_limited: 0, p95_ms: null, trend: [], by_app: [], by_rule: [], non_success_by_code: {}, health: { nodes: [], targets: [], backlog: { count: 0, oldest_at: null, oldest_age_seconds: null } } }), [`GET ${prefix}/logs`]: () => json(200, { items: [], total: 0 }) });
  renderAt("/sync/monitor");
  expect(await screen.findByText("No query calls in this range.")).toBeInTheDocument();
  expect(await screen.findByText("No call logs found.")).toBeInTheDocument();
  expect(await screen.findByText("No replica heartbeats yet.")).toBeInTheDocument();
});

it("shows localized failure feedback for monitoring requests", async () => {
  setup({ [`GET ${prefix}/monitor`]: () => json(503, { code: "integration_unavailable" }) });
  renderAt("/sync/monitor"); expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily unavailable/);
});

it("shows loading feedback while aggregate data is pending", async () => {
  setup({ [`GET ${prefix}/monitor`]: () => new Promise<Response>(() => {}) }); renderAt("/sync/monitor");
  expect(await screen.findByRole("status", { name: "Loading query monitoring" })).toBeInTheDocument();
});

it("preserves log-filter input when delayed overview data arrives", async () => {
  let resolve!: (response: Response) => void;
  setup({ [`GET ${prefix}/monitor`]: () => new Promise<Response>(done => { resolve = done; }) });
  renderAt("/sync/monitor");
  const calls = await screen.findByRole("region", { name: "Call logs" });
  await userEvent.type(within(calls).getByRole("textbox", { name: "requestId" }), "req_kept");
  resolve(json(200, monitor));
  await screen.findByRole("region", { name: "Query overview" });
  expect(within(screen.getByRole("region", { name: "Call logs" })).getByRole("textbox", { name: "requestId" })).toHaveValue("req_kept");
});

it("supports Chinese navigation, metric and health copy", async () => {
  useLanguage.getState().setLang("zh"); setup(); renderAt("/sync/monitor");
  expect(await screen.findByRole("heading", { name: "查询监控" })).toBeInTheDocument();
  expect(await screen.findByRole("region", { name: "查询概览" })).toHaveTextContent("成功率");
  expect(screen.getByRole("region", { name: "服务健康" })).toHaveTextContent("不可达");
});
