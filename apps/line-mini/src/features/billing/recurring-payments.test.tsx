import { act, screen, waitFor, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../../stores/language";
import { useSession } from "../../stores/session";
import { fakeLiff } from "../../test/fakeLiff";
import { ORG, PERSONAL, signedIn, USER } from "../../test/fixtures";
import { json, mockApi } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { configureAuth } from "../auth/session";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { OrdersPage } from "./OrdersPage";
import { PlansPage } from "./PlansPage";

const user = userEventLib.setup({ pointerEventsCheck: 0 });
const subscription = { id: 81, tenant_id: 2, initial_order_id: 71, plan_code: "kinder", period: "month", amount: 2000, currency: "usd", livemode: false, stripe_status: "active", needs_attention: false, cancel_at_period_end: true, paid_through: "2027-01-01T00:00:00Z", next_charge_at: null, blocking: true };
const billing = { subscription, final_ends_at: "2027-07-01T00:00:00Z", portal_ready: true, portal_reason: null };
const routes = {
  "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: "599.00", yearly_price: "5990.00", payments: ["month", "year"].map(period => ({ plan_code: "kinder", period, amount: 2000, currency: "usd", livemode: false })) }]),
  "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
  "GET /api/v1/billing/applications": () => json(200, []),
  "GET /api/v1/billing/payments": () => json(200, []),
  "GET /api/v1/billing/payments/subscription": () => json(200, billing),
  "GET /api/v1/billing/payments/invoices": () => json(200, []),
};

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().choose(null);
  signedIn(USER, [PERSONAL]);
});

function setupLiff() {
  const liff = fakeLiff();
  configureAuth({ liff, search: "", liffTimeoutMs: 0, logoutTimeoutMs: 0, navigate: () => {}, currentPath: () => "/plans", onIdentityChange: () => {} });
  return liff;
}

it("shows paid coverage separately and opens the customer portal in LINE external browser", async () => {
  const liff = setupLiff();
  const backend = mockApi({ ...routes, "POST /api/v1/billing/payments/portal": () => json(200, { url: "http://127.0.0.1:55180/portal" }) });
  renderWithProviders(<PlansPage />, { route: "/plans" });
  const card = await screen.findByTestId("recurring-subscription");
  expect(card).toHaveTextContent("Automatic renewal cancelled");
  expect(card).toHaveTextContent("2027-01-01");
  expect(card).toHaveTextContent("2027-07-01");
  expect(card).toHaveTextContent("No next charge scheduled");
  expect(screen.getByRole("button", { name: "Open plan" })).toBeDisabled();
  await user.click(within(card).getByRole("button", { name: "Manage automatic renewal" }));
  await waitFor(() => expect(liff.openWindow).toHaveBeenCalledExactlyOnceWith({ url: "http://127.0.0.1:55180/portal", external: true }));
  expect(await backend.bodies("POST /api/v1/billing/payments/portal")).toEqual([null]);
});

it.each(["tenant", "logout", "permission"] as const)("ignores a late portal URL after %s change", async change => {
  const liff = setupLiff();
  const owner = { ...ORG, is_owner: true };
  signedIn(USER, [PERSONAL, owner]);
  if (change === "permission") useTenantChoice.getState().choose(ORG.tenant_id);
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const backend = mockApi({ ...routes, "POST /api/v1/billing/payments/portal": async () => { await held; return json(200, { url: "http://127.0.0.1:55180/portal" }); } });
  renderWithProviders(<PlansPage />, { route: "/plans" });
  await user.click(await screen.findByRole("button", { name: "Manage automatic renewal" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/portal")).toBe(1));
  act(() => {
    if (change === "tenant") useTenantChoice.getState().choose(ORG.tenant_id);
    if (change === "logout") useSession.getState().reset();
    if (change === "permission") signedIn(USER, [PERSONAL, { ...ORG, is_owner: false, permissions: [] }]);
  });
  await act(async () => release());
  expect(liff.openWindow).not.toHaveBeenCalled();
});

it("syncs portal return explicitly and lets a failed sync retry", async () => {
  const backend = mockApi({ ...routes, "POST /api/v1/billing/payments/subscription/sync": () => json(503, { code: "payments_unavailable" }) });
  renderWithProviders(<PlansPage />, { route: "/plans?portal_return=1" });
  expect(await screen.findByText("Stripe is temporarily unavailable. Please try again later.")).toBeInTheDocument();
  expect(backend.count("POST /api/v1/billing/payments/subscription/sync")).toBe(1);
  await user.click(screen.getByRole("button", { name: "Sync subscription" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/subscription/sync")).toBe(2));
});

it("can cancel a legacy unpaid order without offering recurring checkout", async () => {
  const order = { id: 71, billing_mode: "one_time", plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false, status: "pending", created_at: new Date().toISOString(), payment_deadline: new Date(Date.now() + 3600000).toISOString(), can_resume: false, can_cancel: true };
  const backend = mockApi({ ...routes,
    "GET /api/v1/billing/payments": () => json(200, [order]),
    "POST /api/v1/billing/payments/71/cancel": () => json(200, { ...order, status: "cancelled", can_cancel: false }),
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const card = await screen.findByRole("listitem");
  expect(within(card).queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
  await user.click(within(card).getByRole("button", { name: "Cancel payment" }));
  await user.click(await screen.findByRole("button", { name: "Confirm cancellation" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/71/cancel")).toBe(1));
});

it("shows renewal invoice amounts without duplicating the initial order", async () => {
  mockApi({ ...routes,
    "GET /api/v1/billing/payments": () => json(200, [{ id: 71, billing_mode: "subscription", invoice_id: 91, plan_code: "kinder", period: "month", amount: 2000, currency: "usd", livemode: false, status: "activated", created_at: "2026-12-01T00:00:00Z" }]),
    "GET /api/v1/billing/payments/invoices": () => json(200, [{ id: 91, status: "paid", total: 2000, amount_paid: 2000, currency: "usd", livemode: false }, { id: 92, status: "open", total: 2100, amount_paid: 0, currency: "usd", livemode: false, period_start: "2027-01-01T00:00:00Z", period_end: "2027-02-01T00:00:00Z" }]),
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const invoices = await screen.findByTestId("payment-invoices");
  await waitFor(() => expect(invoices).toHaveTextContent("#92"));
  expect(invoices).not.toHaveTextContent("#91");
  expect(invoices).toHaveTextContent("open");
  expect(invoices).toHaveTextContent("$21.00");
  expect(screen.getByText("Initial recurring purchase")).toBeInTheDocument();
});

it.each(["month", "year"] as const)("confirms immediate recurring %s checkout in LINE", async period => {
  const liff = setupLiff();
  const backend = mockApi({ ...routes,
    "GET /api/v1/billing/payments/subscription": () => json(200, { ...billing, subscription: null }),
    "POST /api/v1/billing/payments": () => json(201, { payment_url: "http://127.0.0.1:55180/checkout" }),
  });
  renderWithProviders(<PlansPage />, { route: "/plans" });
  await user.click(await screen.findByRole("button", { name: "Open plan" }));
  await user.click(await screen.findByRole("option", { name: period === "month" ? "Monthly" : "Yearly" }));
  expect(await screen.findByText(/Automatically renews/)).toHaveTextContent("starts immediately");
  await user.click(screen.getByRole("button", { name: "Continue to Stripe" }));
  await waitFor(() => expect(liff.openWindow).toHaveBeenCalledExactlyOnceWith({ url: "http://127.0.0.1:55180/checkout", external: true }));
  expect(await backend.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "kinder", period }]);
});
