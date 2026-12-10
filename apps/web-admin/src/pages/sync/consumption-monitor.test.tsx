import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { renderAt, signedIn, userEvent } from "../../test/admin";
import { json } from "../../test/mockApi";

const path = "/api/v1/admin/integration/consumption-monitor";
const monitor = { observed_total: 12, by_status: { PENDING: 1, RETRY_PENDING: 3, SUCCEEDED: 6, EXHAUSTED: 2, DELETED: 0 }, observed_retry_count: 3, exhausted_count: 2, current_retry_count: 1, verification: "complete", checked_at: "2026-12-01T00:00:00Z" };
beforeEach(() => { localStorage.clear(); useLanguage.getState().setLang("en"); });

it("keeps filter context when linking exhausted records and the app", async () => {
  const api = signedIn({ [`GET ${path}`]: () => json(200, monitor) });
  renderAt("/sync/consumption-monitor?appId=2&tenantId=9&ruleCode=R_ABCDEFGH");
  const overview = await screen.findByRole("region", { name: "Processing overview" });
  expect(overview).toHaveTextContent("12"); expect(overview).toHaveTextContent("3"); expect(overview).toHaveTextContent("1");
  expect(screen.getByRole("link", { name: "Exhausted records" })).toHaveAttribute("href", "/sync/consumptions?appId=2&tenantId=9&ruleCode=R_ABCDEFGH&status=EXHAUSTED");
  expect(screen.getByRole("link", { name: "App 2" })).toHaveAttribute("href", "/sync/apps?appId=2");
  const params = new URL(api.calls.find(r => new URL(r.url).pathname === path)!.url).searchParams;
  expect(Object.fromEntries(params)).toMatchObject({ app_id: "2", tenant_id: "9", rule_code: "R_ABCDEFGH" });
  expect(screen.getByText(/issued records.*not.*HTTP/i)).toBeInTheDocument();
  expect(screen.queryByText("appSecret")).toBeNull();
});

it.each(["en", "zh"] as const)("shows unavailable live verification instead of zero in %s", async lang => {
  useLanguage.getState().setLang(lang);
  signedIn({ [`GET ${path}`]: () => json(200, { ...monitor, current_retry_count: null, checked_at: null, verification: "unavailable" }) });
  renderAt("/sync/consumption-monitor");
  const overview = await screen.findByRole("region", { name: lang === "en" ? "Processing overview" : "处理概览" });
  expect(within(overview).getByText("—")).toBeInTheDocument();
  expect(overview).toHaveTextContent(lang === "en" ? "Unable to verify" : "无法核验");
});

it("applies filter inputs before navigation", async () => {
  const api = signedIn({ [`GET ${path}`]: () => json(200, monitor) });
  renderAt("/sync/consumption-monitor");
  await screen.findByRole("region", { name: "Processing overview" });
  await userEvent.type(screen.getByRole("textbox", { name: "App ID" }), "2");
  await userEvent.type(screen.getByRole("textbox", { name: "Tenant ID" }), "9");
  await userEvent.click(screen.getByRole("button", { name: "Search" }));
  await waitFor(() => expect(api.calls.some(r => new URL(r.url).searchParams.get("tenant_id") === "9")).toBe(true));
  expect(screen.getByRole("link", { name: "Exhausted records" })).toHaveAttribute("href", "/sync/consumptions?appId=2&tenantId=9&status=EXHAUSTED");
});

it.each(["empty", "error", "pending"])("shows %s monitor feedback", async state => {
  signedIn({ [`GET ${path}`]: () => state === "pending" ? new Promise<Response>(() => {}) : state === "error" ? json(503, { code: "integration_unavailable" }) : json(200, { ...monitor, observed_total: 0, by_status: { PENDING: 0, RETRY_PENDING: 0, SUCCEEDED: 0, EXHAUSTED: 0, DELETED: 0 }, observed_retry_count: 0, exhausted_count: 0, current_retry_count: 0 }) });
  renderAt("/sync/consumption-monitor");
  if (state === "pending") expect(await screen.findByRole("status", { name: "Loading processing monitoring" })).toBeInTheDocument();
  else if (state === "error") expect(await screen.findByRole("alert")).toHaveTextContent(/temporarily unavailable/i);
  else expect(await screen.findByText("No issued processing records.")).toBeInTheDocument();
});
