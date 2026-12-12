import { act, screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { en, renderAt, signedIn, userEvent } from "../test/app";
import { json } from "../test/mockApi";
import { ORG, PERSONAL, USER } from "../test/fixtures";
import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";

const pending = { id: 71, tenant_id: 2, plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false, status: "pending", created_at: new Date().toISOString(), payment_deadline: new Date(Date.now() + 3600000).toISOString(), can_resume: true, can_cancel: true, subscription_ends_at: null };

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().reset();
});

it("discovers pending orders and confirms cancellation without changing subscriptions", async () => {
  let cancelled = false;
  const backend = signedIn({
    "GET /api/v1/billing/payments": () => json(200, [{ ...pending, status: cancelled ? "cancelled" : "pending", can_resume: !cancelled, can_cancel: !cancelled }]),
    "POST /api/v1/billing/payments/71/cancel": () => { cancelled = true; return json(200, { ...pending, status: "cancelled" }); },
  });
  renderAt("/orders");
  await screen.findByRole("heading", { name: "My orders" });
  const row = await screen.findByRole("row", { name: /#71/ });
  expect(screen.getByText("1 pending payment(s)")).toBeInTheDocument();
  expect(within(row).getByText("$20.00 USD")).toBeInTheDocument();
  await userEvent.click(within(row).getByRole("button", { name: "Cancel payment" }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent("#71");
  expect(dialog).toHaveTextContent("subscription and quota are unchanged");
  expect(backend.count("POST /api/v1/billing/payments/71/cancel")).toBe(0);
  await userEvent.click(within(dialog).getByRole("button", { name: "Confirm cancellation" }));
  await screen.findByText("Cancelled");
  expect(screen.queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
});

it("blocks a second action on the same order while the first request is pending", async () => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const backend = signedIn({
    "GET /api/v1/billing/payments": () => json(200, [pending]),
    "POST /api/v1/billing/payments/71/resume": async () => { await held; return json(200, { order: pending, payment_url: null }); },
  });
  renderAt("/orders");
  await screen.findByRole("row", { name: /#71/ });
  const buttons = screen.getAllByRole("button", { name: "Continue payment" });
  await userEvent.click(buttons[0]!);
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/71/resume")).toBe(1));
  expect(buttons[1]).toBeDisabled();
  release();
});

it("resumes a paid order by showing its latest result without another payment", async () => {
  const backend = signedIn({
    "GET /api/v1/billing/payments": () => json(200, [{ ...pending, status: backend.count("POST /api/v1/billing/payments/71/resume") ? "activated" : "pending", can_resume: !backend.count("POST /api/v1/billing/payments/71/resume"), can_cancel: !backend.count("POST /api/v1/billing/payments/71/resume") }]),
    "POST /api/v1/billing/payments/71/resume": () => json(200, { order: { ...pending, status: "activated" }, payment_url: null }),
  });
  renderAt("/orders");
  const row = await screen.findByRole("row", { name: /#71/ });
  await userEvent.click(within(row).getByRole("button", { name: "Continue payment" }));
  await waitFor(() => expect(screen.getByRole("row", { name: /#71/ })).toHaveTextContent("Activated"));
  expect(backend.count("POST /api/v1/billing/payments")).toBe(0);
});

it("shows the original pending order instead of another creation in the plan dialog", async () => {
  const backend = signedIn({
    "GET /api/v1/billing/payments": () => json(200, [pending]),
    "GET /api/v1/billing/plans": () => json(200, [{ code: "kinder", monthly_quota: 100, member_limit: 1, tenant_kind: "personal", monthly_price: null, yearly_price: "888.00", payments: [{ plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false }] }]),
    "GET /api/v1/billing/usage": () => json(200, { plan: null, active: false, month: { quota: 0, used: 0, remaining: 0 }, free: { remaining: 0 }, payments: [] }),
    "GET /api/v1/billing/applications": () => json(200, []),
  });
  renderAt("/plans");
  await userEvent.click(await screen.findByRole("button", { name: en("plans.apply") }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("radio", { name: en("plans.yearly") }));
  expect(await within(dialog).findByText(/unpaid order already exists/)).toBeInTheDocument();
  expect(within(dialog).getByRole("button", { name: "Continue payment" })).toBeInTheDocument();
  expect(within(dialog).queryByRole("button", { name: "Continue to Stripe" })).not.toBeInTheDocument();
  expect(backend.count("POST /api/v1/billing/payments")).toBe(0);
});

it("clears the old order and ignores a late action after switching tenants", async () => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const backend = signedIn({
    "GET /api/v1/billing/payments": request => json(200, request.headers.get("X-Tenant-Id") ? [] : [pending]),
    "POST /api/v1/billing/payments/71/resume": async () => { await held; return json(200, { order: pending, payment_url: null }); },
  }, { tenants: [PERSONAL, { ...ORG, is_owner: true }] });
  renderAt("/orders");
  const row = await screen.findByRole("row", { name: /#71/ });
  await userEvent.click(within(row).getByRole("button", { name: "Continue payment" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/71/resume")).toBe(1));
  act(() => useTenantChoice.getState().choose(ORG.tenant_id));
  await waitFor(() => expect(screen.queryByRole("row", { name: /#71/ })).not.toBeInTheDocument());
  await act(async () => { release(); await held; });
  expect(screen.queryByText("#71")).not.toBeInTheDocument();
  expect(backend.count("POST /api/v1/billing/payments/71/resume")).toBe(1);
});

it("does not query or expose orders for a member without payment permission", async () => {
  const backend = signedIn({}, { tenants: [PERSONAL, ORG] });
  useTenantChoice.getState().bindUser(USER.user_id!);
  useTenantChoice.getState().setTenants([PERSONAL, ORG]);
  useTenantChoice.getState().choose(ORG.tenant_id);
  renderAt("/orders");
  await screen.findByRole("heading", { name: "My orders" });
  expect(screen.queryByRole("link", { name: "My orders" })).not.toBeInTheDocument();
  expect(backend.count("GET /api/v1/billing/payments")).toBe(0);
});

it("shows a stale pending order as expired at its original deadline", async () => {
  signedIn({ "GET /api/v1/billing/payments": () => json(200, [{ ...pending, payment_deadline: new Date(Date.now() - 1000).toISOString() }]) });
  renderAt("/orders");
  expect(await screen.findByRole("row", { name: /#71/ })).toHaveTextContent("Expired");
  expect(screen.queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
});

it("shows a retryable service error instead of an empty history", async () => {
  const backend = signedIn({ "GET /api/v1/billing/payments": () => json(503, { code: "payments_unavailable" }) });
  const { queryClient } = renderAt("/orders");
  expect((await screen.findAllByRole("alert"))[0]).toHaveTextContent(en("err.payments_unavailable"));
  expect(screen.queryByText(en("payments.empty"))).not.toBeInTheDocument();
  await waitFor(() => expect(queryClient.isFetching({ queryKey: ["payments"] })).toBe(0));
  const reload = screen.getByRole("button", { name: /Reload orders$/ });
  expect(reload).toBeEnabled();
  const before = backend.count("GET /api/v1/billing/payments");
  await userEvent.click(reload);
  await waitFor(() => expect(backend.count("GET /api/v1/billing/payments")).toBe(before + 1));
});

it("offers plans only after a successful empty history", async () => {
  signedIn({ "GET /api/v1/billing/payments": () => json(200, []) });
  renderAt("/orders");
  expect(await screen.findByText(en("payments.empty"))).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Plans" })).toBeInTheDocument();
});

it("does not choose an order automatically when multiple payments are pending", async () => {
  signedIn({ "GET /api/v1/billing/payments": () => json(200, [pending, { ...pending, id: 72 }]) });
  renderAt("/orders");
  const reminder = await screen.findByRole("alert");
  expect(reminder).toHaveTextContent("2 pending payment(s)");
  expect(within(reminder).queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
  expect(within(reminder).getByRole("link", { name: "View orders" })).toBeInTheDocument();
});

it("filters history and refreshes confirming orders without offering cancellation", async () => {
  const backend = signedIn({
    "GET /api/v1/billing/payments": () => json(200, [{ ...pending, status: "confirming", can_resume: false, can_cancel: false }, { ...pending, id: 72, status: "expired", can_resume: false, can_cancel: false }]),
    "POST /api/v1/billing/payments/71/recheck": () => json(200, { ...pending, status: "confirming" }),
  });
  renderAt("/orders");
  await screen.findByText("#71");
  expect(screen.queryByRole("button", { name: "Cancel payment" })).not.toBeInTheDocument();
  expect(screen.getByRole("row", { name: /#71/ })).toHaveTextContent("Do not pay again");
  await userEvent.click(screen.getByRole("button", { name: "Refresh status" }));
  await waitFor(() => expect(backend.count("POST /api/v1/billing/payments/71/recheck")).toBe(1));
  await userEvent.click(screen.getByRole("radio", { name: "Cancelled / expired" }));
  expect(screen.queryByText("#71")).not.toBeInTheDocument();
  expect(screen.getByText("#72")).toBeInTheDocument();
});
