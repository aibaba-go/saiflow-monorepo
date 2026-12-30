import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn, userEvent } from "../test/app";
import { ORG, PERSONAL } from "../test/fixtures";
import { json } from "../test/mockApi";

const subscription = { id: 81, tenant_id: 2, initial_order_id: 71, plan_code: "kinder", period: "month", amount: 2000, currency: "usd", livemode: false, stripe_status: "active", needs_attention: false, cancel_at_period_end: true, paid_through: "2027-01-01T00:00:00Z", next_charge_at: null, blocking: true };
const billing = { subscription, final_ends_at: "2027-07-01T00:00:00Z", portal_ready: true, portal_reason: null };
const routes = {
  "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: "599.00", yearly_price: "5990.00", payments: [{ plan_code: "kinder", period: "month", amount: 2000, currency: "usd", livemode: false }] }]),
  "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
  "GET /api/v1/billing/applications": () => json(200, []),
  "GET /api/v1/billing/payments": () => json(200, []),
  "GET /api/v1/billing/payments/subscription": () => json(200, billing),
  "GET /api/v1/billing/payments/invoices": () => json(200, []),
};

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().reset();
});

it("separates paid-through from overall old coverage after cancelling renewal", async () => {
  signedIn(routes);
  renderAt("/plans");
  const card = await screen.findByTestId("recurring-subscription");
  expect(card).toHaveTextContent("Automatic renewal cancelled");
  expect(card).toHaveTextContent("2027-01-01");
  expect(card).toHaveTextContent("2027-07-01");
  expect(card).toHaveTextContent("No next charge scheduled");
  expect(within(card).getByRole("button", { name: "Manage automatic renewal" })).toBeEnabled();
  expect(within(screen.getByTestId("plan-kinder")).getByRole("button")).toBeDisabled();
});

it("consumes portal return once through an explicit sync and reports failure", async () => {
  const backend = signedIn({ ...routes, "POST /api/v1/billing/payments/subscription/sync": () => json(503, { code: "payments_unavailable" }) });
  renderAt("/plans?portal_return=1");
  expect(await screen.findByText(en("err.payments_unavailable"))).toBeInTheDocument();
  expect(backend.count("POST /api/v1/billing/payments/subscription/sync")).toBe(1);
  expect(backend.count("POST /api/v1/billing/payments/portal")).toBe(0);
  await userEvent.click(screen.getByRole("button", { name: "Sync subscription" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/subscription/sync")).toBe(2));
});

it("does not display a late portal failure after switching tenants", async () => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const backend = signedIn({ ...routes,
    "GET /api/v1/billing/payments/subscription": request => json(200, request.headers.get("X-Tenant-Id") ? { ...billing, subscription: null } : billing),
    "POST /api/v1/billing/payments/portal": async () => { await held; return json(503, { code: "payments_unavailable" }); },
  }, { tenants: [PERSONAL, { ...ORG, is_owner: true }] });
  renderAt("/plans");
  await userEvent.click(await screen.findByRole("button", { name: "Manage automatic renewal" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/portal")).toBe(1));
  await act(async () => useTenantChoice.getState().choose(ORG.tenant_id));
  await act(async () => release());
  await waitFor(() => expect(screen.queryByTestId("recurring-subscription")).not.toBeInTheDocument());
  expect(screen.queryByText(en("err.payments_unavailable"))).not.toBeInTheDocument();
});

it("can cancel a legacy unpaid order without offering recurring checkout", async () => {
  const order = { id: 71, billing_mode: "one_time", plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false, status: "pending", created_at: new Date().toISOString(), payment_deadline: new Date(Date.now() + 3600000).toISOString(), can_resume: false, can_cancel: true };
  const backend = signedIn({ ...routes,
    "GET /api/v1/billing/payments": () => json(200, [order]),
    "POST /api/v1/billing/payments/71/cancel": () => json(200, { ...order, status: "cancelled", can_cancel: false }),
  });
  renderAt("/orders");
  const row = await screen.findByRole("row", { name: /#71/ });
  expect(within(row).queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
  await userEvent.click(within(row).getByRole("button", { name: "Cancel payment" }));
  await userEvent.click(await screen.findByRole("button", { name: "Confirm cancellation" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/71/cancel")).toBe(1));
});

it("shows unpaid renewal invoices without duplicating the initial order", async () => {
  signedIn({ ...routes,
    "GET /api/v1/billing/payments": () => json(200, [{ id: 71, billing_mode: "subscription", invoice_id: 91, plan_code: "kinder", period: "month", amount: 2000, currency: "usd", livemode: false, status: "activated", created_at: "2026-12-01T00:00:00Z" }]),
    "GET /api/v1/billing/payments/invoices": () => json(200, [{ id: 91, status: "paid", billing_reason: "subscription_create", total: 2000, amount_paid: 2000, currency: "usd", livemode: false }, { id: 92, status: "open", billing_reason: "subscription_cycle", total: 2100, amount_paid: 0, currency: "usd", livemode: false, period_start: "2027-01-01T00:00:00Z", period_end: "2027-02-01T00:00:00Z" }]),
  });
  renderAt("/orders");
  const invoices = await screen.findByTestId("payment-invoices");
  await waitFor(() => expect(invoices).toHaveTextContent("#92"));
  expect(invoices).not.toHaveTextContent("#91");
  expect(invoices).toHaveTextContent("open");
  expect(invoices).toHaveTextContent("$21.00");
  expect(await screen.findByText("Initial recurring purchase")).toBeInTheDocument();
});
