import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../stores/language";
import { renderAt, signedIn, userEvent, zh } from "../test/admin";
import { json } from "../test/mockApi";

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("zh");
});

it("shows recurring relationships and actual renewal invoices without unpaid cancellation", async () => {
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, []),
    "GET /api/v1/admin/payment-subscriptions": () => json(200, [{ id: 81, tenant_id: 2, initial_order_id: 71, plan_code: "starter", period: "month", amount: 2000, currency: "usd", livemode: false, stripe_status: "active", needs_attention: false, cancel_at_period_end: true, paid_through: "2027-01-01T00:00:00Z", next_charge_at: null, stripe_subscription_id: "sub_original", stripe_customer_id: "cus_tenant", stripe_price_id: "price_month", blocking: true }]),
    "GET /api/v1/admin/payment-invoices": () => json(200, [{ id: 91, recurring_subscription_id: 81, stripe_invoice_id: "in_renewal", status: "open", billing_reason: "subscription_cycle", amount_paid: 0, total: 2100, currency: "usd", livemode: false, period_start: "2027-01-01T00:00:00Z", period_end: "2027-02-01T00:00:00Z", needs_attention: false }]),
    "POST /api/v1/admin/payment-subscriptions/81/recheck": () => json(200, { id: 81 }),
  });
  renderAt("/payment-orders");
  const relation = (await screen.findByText("sub_original")).closest("tr")!;
  expect(relation).toHaveTextContent("自动续费已取消，已付周期结束前可用");
  expect(within(relation).queryByRole("button", { name: zh("payments.cancel") })).not.toBeInTheDocument();
  const invoice = (await screen.findByText("in_renewal")).closest("tr")!;
  expect(invoice).toHaveTextContent("21.00");
  expect(invoice).toHaveTextContent("open");
  await userEvent.click(within(relation).getByRole("button", { name: zh("payments.recheck") }));
  await waitFor(() => expect(backend.count("POST /api/v1/admin/payment-subscriptions/81/recheck")).toBe(1));
});

it("does not offer an expiry editor for invoice-linked paid rights", async () => {
  signedIn({
    "GET /api/v1/admin/tenants/2/subscription/expiry": () => json(200, { subscription_id: 41, final_ends_at: "2027-01-01T00:00:00Z", editable: false, reason: "stripe_period_managed" }),
    "GET /api/v1/admin/tenants/2/subscriptions": () => json(200, []),
    "GET /api/v1/admin/tenants/2/reservations": () => json(200, []),
  });
  renderAt("/tenants/2/billing");
  expect(await screen.findByText("此已付周期由 Stripe 账单管理，不能手动修改。" )).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: zh("billing.expiryEdit") })).not.toBeInTheDocument();
});

it("shows portal readiness failure without disabling catalog prices", async () => {
  signedIn({
    "GET /api/v1/admin/plans": () => json(200, [{ code: "starter", monthly_quota: 300, member_limit: 2, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00" }]),
    "GET /api/v1/admin/payment-links": () => json(200, { configured: true, portal_ready: false, portal_reason: "payment_portal_not_ready", links: [] }),
  });
  renderAt("/plans");
  expect(await screen.findByText("客户门户未就绪，暂不能新开通自动续费。" )).toBeInTheDocument();
  const row = (await screen.findByText("Starter")).closest("tr")!;
  expect(within(row).getByRole("button", { name: zh("plans.edit") })).toBeEnabled();
});
