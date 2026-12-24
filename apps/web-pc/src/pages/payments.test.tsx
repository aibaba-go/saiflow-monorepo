import { act, screen, waitFor, within } from "@testing-library/react";
import { useLocation } from "react-router-dom";
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { AppRoutes } from "../App";
import { translate } from "../i18n";
import { renderWithProviders } from "../test/render";
import { ORG, PERSONAL } from "../test/fixtures";

import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn, userEvent } from "../test/app";
import { json, mockApi } from "../test/mockApi";

vi.mock("../config", async (original) => ({ ...await original<typeof import("../config")>(), liffId: "123-test-liff" }));

afterEach(() => vi.restoreAllMocks());

const option = { plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false };
const order = { id: 1, tenant_id: 2, applicant_user_id: 7, plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false, status: "activated", created_at: "2026-12-10T00:00:00Z", subscription_starts_at: "2026-12-10T00:00:00Z", subscription_ends_at: "2027-12-10T00:00:00Z" };

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().reset();
});

it.each(["month", "year"] as const)("routes the priced %s to Stripe and only offers offline for the other period (FR-SYS-183)", async (period) => {
  const backend = signedIn({
    "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: period === "month" ? "888.00" : null, yearly_price: period === "year" ? "888.00" : null, payments: [option, { ...option, period: "month" }] }]),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [option] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, [order]),
    "POST /api/v1/billing/payments": () => json(409, { code: "payment_unavailable" }),
  });
  renderAt("/plans");
  const card = await screen.findByTestId("plan-kinder");
  expect(within(card).getAllByRole("button")).toHaveLength(1);
  await userEvent.click(within(card).getByRole("button", { name: en("plans.apply") }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("radio", { name: en(period === "month" ? "plans.yearly" : "plans.monthly") }));
  expect(within(dialog).getByRole("button", { name: en("plans.submitApplication") })).toBeEnabled();
  expect(within(dialog).queryByRole("button", { name: en("payments.continue") })).not.toBeInTheDocument();
  await userEvent.click(within(dialog).getByRole("radio", { name: en(period === "month" ? "plans.monthly" : "plans.yearly") }));
  expect(dialog).toHaveTextContent("$20.00");
  expect(dialog).toHaveTextContent(en("payments.test"));
  expect(dialog).toHaveTextContent("Automatically renews");
  expect(dialog).toHaveTextContent("starts immediately");
  await userEvent.click(within(dialog).getByRole("button", { name: en("payments.continue") }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments")).toBe(1));
  expect(await within(dialog).findByText(en("err.payment_unavailable"))).toBeInTheDocument();
  expect(await backend.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "kinder", period }]);
  expect(backend.count("POST /api/v1/billing/applications")).toBe(0);
  expect(screen.queryByText(en("plans.received"))).not.toBeInTheDocument();
  expect(await screen.findByRole("link", { name: en("payments.viewOrders") })).toBeInTheDocument();
});

it("offers both Starter periods but keeps an unconfigured plan offline (FR-SYS-183)", async () => {
  signedIn({
    "GET /api/v1/billing/plans": () => json(200, [
      { code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00", payments: ["month", "year"].map((period) => ({ ...option, plan_code: "starter", period })) },
      { code: "intermediate", monthly_quota: 10000, member_limit: 10, tenant_kind: "organization", monthly_price: null, yearly_price: null, payments: [] },
    ]),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, []),
  }, { tenants: [PERSONAL, { ...ORG, is_owner: true }] });
  localStorage.setItem("saiflow.pc.tenant.7", "5");
  renderAt("/plans");
  const starter = await screen.findByTestId("plan-starter");
  const intermediate = screen.getByTestId("plan-intermediate");
  expect(within(intermediate).getAllByRole("button")).toHaveLength(1);
  await userEvent.click(within(starter).getByRole("button", { name: en("plans.apply") }));
  const dialog = await screen.findByRole("dialog");
  expect(within(dialog).getByRole("button", { name: en("payments.continue") })).toBeEnabled();
  await userEvent.click(within(dialog).getByRole("radio", { name: en("plans.yearly") }));
  expect(within(dialog).getByRole("button", { name: en("payments.continue") })).toBeEnabled();
});

it.each(["permission", "application"] as const)("hides online entry when blocked by %s (FR-SYS-183)", async (blocked) => {
  const backend = signedIn({
    "GET /api/v1/billing/plans": () => json(200, [{ code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00", payments: [{ ...option, plan_code: "starter" }] }]),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, blocked === "application" ? [{ id: 1, plan_code: "starter", period: "month", status: "pending", created_at: "2026-12-10T00:00:00Z" }] : []),
    "GET /api/v1/billing/payments": () => json(200, []),
  }, { tenants: [PERSONAL, { ...ORG, is_owner: blocked === "application", permissions: [] }] });
  localStorage.setItem("saiflow.pc.tenant.7", "5");
  renderAt("/plans");
  await screen.findByTestId("plan-starter");
  if (blocked === "application") await screen.findByText(/in review/);
  const action = within(screen.getByTestId("plan-starter")).queryByRole("button", { name: en("plans.apply") });
  if (blocked === "permission") {
    expect(action).not.toBeInTheDocument();
    expect(backend.count("GET /api/v1/billing/payments")).toBe(0);
  } else {
    expect(action).toBeDisabled();
  }
});

it.each([
  ["en", "automatically"], ["th", "อัตโนมัติ"], ["zh", "自动续费"],
] as const)("describes recurring payment in %s plan guidance (FR-SYS-183)", (language, wording) => {
  expect(translate(language, "plans.subtitle")).toContain(wording);
});

it("prevents duplicate payment creation while the request is pending (FR-SYS-183)", async () => {
  let finish!: () => void;
  const backend = signedIn({
    "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: null, yearly_price: "888.00", payments: [option] }]),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [option] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, []),
    "POST /api/v1/billing/payments": async () => { await new Promise<void>((resolve) => { finish = resolve; }); return json(409, { code: "payment_unavailable" }); },
  });
  renderAt("/plans");
  await userEvent.click(await screen.findByRole("button", { name: en("plans.apply") }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("radio", { name: en("plans.yearly") }));
  const confirm = within(dialog).getByRole("button", { name: en("payments.continue") });
  await userEvent.click(confirm);
  await waitFor(() => expect(confirm).toBeDisabled());
  await userEvent.click(confirm);
  expect(backend.count("POST /api/v1/billing/payments")).toBe(1);
  await act(async () => finish());
  expect(await within(dialog).findByText(en("err.payment_unavailable"))).toBeInTheDocument();
});

it.each(["failed", "expired", "needs_attention"] as const)("shows a terminal %s result without polling (FR-SYS-185)", async (status) => {
  signedIn({ "GET /api/v1/billing/payments/result": () => json(200, { ...order, status }) });
  renderAt("/billing/return?session_id=cs_test");
  expect(await screen.findByText(en(`payments.status.${status}`))).toBeInTheDocument();
  expect(screen.getByText(en(status === "needs_attention" ? "payments.manual" : "payments.incomplete"))).toBeInTheDocument();
  expect(screen.getByRole("link", { name: en("payments.plans") })).toHaveAttribute("href", "/plans");
});

it("shows manual handling alongside activated history (FR-SYS-184)", async () => {
  signedIn({
    "GET /api/v1/billing/plans": () => json(200, []),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, [order, { ...order, id: 2, status: "needs_attention", subscription_ends_at: null }]),
  });
  renderAt("/orders");
  expect(await screen.findByText(en("payments.manual"))).toBeInTheDocument();
  expect(screen.getByRole("row", { name: /#1 / })).toHaveTextContent(en("payments.status.activated"));
  expect(screen.getByText(/2027-12-10/)).toBeInTheDocument();
});

it("shows activated result with subscription dates without posting activation (FR-SYS-185)", async () => {
  const backend = signedIn({ "GET /api/v1/billing/payments/result": () => json(200, order) });
  renderAt("/billing/return?session_id=cs_test");
  expect(await screen.findByText(en("payments.status.activated"))).toBeInTheDocument();
  expect(screen.getByText(/2027-12-10/)).toBeInTheDocument();
  expect(backend.calls.filter((r) => r.method === "POST")).toHaveLength(0);
});

it("polls from pending to activated and never posts activation (FR-SYS-185)", async () => {
  const backend = signedIn({ "GET /api/v1/billing/payments/result": () => json(200, backend.count("GET /api/v1/billing/payments/result") < 2 ? { ...order, status: "pending" } : order) });
  renderAt("/billing/return?session_id=cs_test");
  expect(await screen.findByText(en("payments.confirming"))).toBeInTheDocument();
  expect(await screen.findByText(en("payments.status.activated"), {}, { timeout: 4000 })).toBeInTheDocument();
  expect(backend.calls.filter((r) => r.method === "POST")).toHaveLength(0);
});

it("stops polling at sixty seconds without asserting payment failure (FR-SYS-185)", async () => {
  let timeout!: () => void;
  const timers: Window = window;
  const original = timers.setTimeout.bind(timers);
  vi.spyOn(timers, "setTimeout").mockImplementation((handler, delay, ...args) => {
    if (delay === 60000) timeout = handler as () => void;
    return original(handler, delay, ...args);
  });
  const backend = signedIn({ "GET /api/v1/billing/payments/result": () => json(200, { ...order, status: "confirming" }) });
  renderAt("/billing/return?session_id=cs_test");
  await screen.findByText(en("payments.confirming"));
  await act(async () => timeout());
  expect(await screen.findByText(en("payments.timeout"))).toBeInTheDocument();
  const count = backend.count("GET /api/v1/billing/payments/result");
  await act(async () => { await new Promise((resolve) => original(resolve, 2200)); });
  expect(backend.count("GET /api/v1/billing/payments/result")).toBe(count);
  expect(screen.queryByText(en("payments.status.failed"))).not.toBeInTheDocument();
});

it("isolates payment result requests across organization switches (FR-SYS-185)", async () => {
  const backend = signedIn({ "GET /api/v1/billing/payments/result": (r) => r.headers.get("X-Tenant-Id") === "5" ? json(200, { ...order, tenant_id: 5 }) : json(404, { code: "not_found" }) }, { tenants: [PERSONAL, { ...ORG, is_owner: true }] });
  localStorage.setItem("saiflow.pc.tenant.7", "5");
  renderAt("/billing/return?session_id=cs_test");
  await screen.findByText(en("payments.status.activated"));
  await act(async () => useTenantChoice.getState().choose(null));
  expect(await screen.findByText(en("payments.notFound"))).toBeInTheDocument();
  expect(screen.queryByText(en("payments.status.activated"))).not.toBeInTheDocument();
  expect(backend.calls.filter((r) => new URL(r.url).pathname.endsWith("/result")).map((r) => r.headers.get("X-Tenant-Id"))).toEqual(["5", null]);
});

it.each([false, true])("stops waiting when payment becomes cancelled (direct=%s)", async (direct) => {
  const path = "GET /api/v1/billing/payments/result";
  const backend = signedIn({ [path]: () => json(200, { ...order, status: !direct && backend.count(path) === 1 ? "confirming" : "cancelled", subscription_ends_at: null, cancelled_at: "2026-12-10T01:00:00Z" }) });
  renderAt("/billing/return?session_id=cs_cancelled");
  if (!direct) await screen.findByText(en("payments.confirming"));
  expect(await screen.findByText("Cancelled", {}, { timeout: 4000 })).toBeInTheDocument();
  expect(screen.getByText(/subscription and quota are unchanged/)).toBeInTheDocument();
  const count = backend.count(path);
  await act(async () => { await new Promise(r => window.setTimeout(r, 4200)); });
  expect(backend.count(path)).toBe(count);
  expect(backend.calls.filter(r => r.method === "POST")).toHaveLength(0);
  expect(backend.count("GET /api/v1/billing/usage")).toBe(0);
  expect(screen.queryByText(en("payments.confirming"))).not.toBeInTheDocument();
}, 10000);

it("returns to plans without creating a payment and creates a new order only after confirming again", async () => {
  const backend = signedIn({
    "GET /api/v1/billing/payments/result": () => json(200, { ...order, status: "cancelled", subscription_ends_at: null }),
    "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: "10.00", yearly_price: null, payments: [{ ...option, period: "month" }] }]),
    "POST /api/v1/billing/payments": () => json(201, { order: { ...order, id: 2, status: "pending", period: "month", subscription_ends_at: null }, payment_url: "http://localhost/checkout?client_reference_id=new-reference" }),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, [{ ...order, status: "cancelled", subscription_ends_at: null }]),
  });
  renderAt("/billing/return?session_id=cs_cancelled");
  await screen.findByText("Cancelled");
  await userEvent.click(screen.getByRole("link", { name: en("payments.plans") }));
  await screen.findByRole("link", { name: en("payments.viewOrders") });
  expect(backend.calls.filter(r => r.method === "POST")).toHaveLength(0);
  await userEvent.click(within(await screen.findByTestId("plan-kinder")).getByRole("button", { name: en("plans.apply") }));
  const dialog = await screen.findByRole("dialog");
  expect(backend.calls.filter(r => r.method === "POST")).toHaveLength(0);
  await userEvent.click(within(dialog).getByRole("button", { name: en("payments.continue") }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments")).toBe(1));
  expect(await backend.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "kinder", period: "month" }]);
  expect(backend.count("POST /api/v1/billing/applications")).toBe(0);
  expect(screen.queryByText(en("plans.received"))).not.toBeInTheDocument();
});

it("retains cancelled history without activation dates", async () => {
  signedIn({
    "GET /api/v1/billing/plans": () => json(200, []),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, [{ ...order, status: "cancelled", subscription_ends_at: null }]),
  });
  renderAt("/orders");
  expect(await screen.findByText("Cancelled")).toBeInTheDocument();
  expect(screen.getByText(/\$20.00/)).toBeInTheDocument();
  expect(screen.queryByText(/New expiry date/)).not.toBeInTheDocument();
});

it("isolates cancelled results across tenants", async () => {
  signedIn({ "GET /api/v1/billing/payments/result": r => r.headers.get("X-Tenant-Id") === "5" ? json(200, { ...order, status: "cancelled", subscription_ends_at: null }) : json(404, { code: "not_found" }) }, { tenants: [PERSONAL, { ...ORG, is_owner: true }] });
  localStorage.setItem("saiflow.pc.tenant.7", "5");
  renderAt("/billing/return?session_id=cs_cancelled");
  await screen.findByText("Cancelled");
  await act(async () => useTenantChoice.getState().choose(null));
  expect(await screen.findByText(en("payments.notFound"))).toBeInTheDocument();
  expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();
});

it("preserves full return URL through login (FR-SYS-185)", async () => {
  const backend = mockApi({ "GET /api/v1/me": () => json(401, { code: "unauthenticated" }) });
  function LocationProbe() { const location = useLocation(); return <output data-testid="location">{location.pathname + location.search}</output>; }
  renderWithProviders(<><AppRoutes /><LocationProbe /></>, { route: "/billing/return?session_id=cs_test" });
  expect(await screen.findByRole("link", { name: "View result in LINE Mini" })).toHaveAttribute("href", "https://liff.line.me/123-test-liff?payment_session=cs_test");
  expect(backend.count("GET /api/v1/billing/payments/result")).toBe(0);
  await userEvent.click(screen.getByRole("link", { name: "Log in on PC" }));
  expect(await screen.findByText(en("login.title"))).toBeInTheDocument();
  expect(screen.getByTestId("location")).toHaveTextContent("/login?next=%2Fbilling%2Freturn%3Fsession_id%3Dcs_test");
  expect(screen.queryByText(en("payments.result"))).not.toBeInTheDocument();
});
