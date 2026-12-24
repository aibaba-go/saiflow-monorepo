import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";
import { act } from "@testing-library/react";

import { useLanguage } from "../stores/language";
import { renderAt, signedIn, userEvent, zh } from "../test/admin";
import { json } from "../test/mockApi";

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("zh");
});

it("configures a recurring monthly Price without shared-link return warning (FR-SYS-186)", async () => {
  const link = { plan_code: "starter", period: "month", url: "https://buy.stripe.com/4gMdR99prgJd2cx0h0aVa01", amount: 2000, currency: "usd", livemode: false, return_url_ok: false, stripe_price_id: "price_month", interval: "month", interval_count: 1 };
  const backend = signedIn({
    "GET /api/v1/admin/plans": () => json(200, [{ code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00" }]),
    "GET /api/v1/admin/payment-links": () => json(200, { configured: true, secret_key_configured: true, webhook_secret_configured: true, links: [link] }),
    "PUT /api/v1/admin/plans/starter/payment-links/month": () => json(200, { link: null }),
  });
  renderAt("/plans");
  const row = (await screen.findByText("Starter")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: zh("payments.configureMonth") }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).not.toHaveTextContent(zh("payments.returnWarning"));
  expect(dialog).toHaveTextContent("price_month");
  expect(dialog).toHaveTextContent(zh("payments.test"));
  await userEvent.clear(within(dialog).getByLabelText(zh("payments.url")));
  await userEvent.click(within(dialog).getByRole("button", { name: zh("common.save") }));
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  await waitFor(async () => expect(await backend.bodies("PUT /api/v1/admin/plans/starter/payment-links/month")).toEqual([{ url: null }]));
});

it("disables only payment link editing when Stripe is unconfigured (FR-SYS-186)", async () => {
  signedIn({
    "GET /api/v1/admin/plans": () => json(200, [{ code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00" }]),
    "GET /api/v1/admin/payment-links": () => json(200, { configured: false, secret_key_configured: false, webhook_secret_configured: true, links: [] }),
  });
  renderAt("/plans");
  const row = (await screen.findByText("Starter")).closest("tr")!;
  expect(await screen.findByText(zh("payments.notConfigured"))).toBeInTheDocument();
  expect(within(row).getByRole("button", { name: zh("payments.configureMonth") })).toBeDisabled();
  expect(within(row).getByRole("button", { name: zh("payments.configureYear") })).toBeDisabled();
  expect(within(row).getByRole("button", { name: zh("plans.edit") })).toBeEnabled();
});

it("retains the old link and displays the rejected link field (FR-SYS-186)", async () => {
  const url = "https://buy.stripe.com/4gMdR99prgJd2cx0h0aVa01";
  signedIn({
    "GET /api/v1/admin/plans": () => json(200, [{ code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00" }]),
    "GET /api/v1/admin/payment-links": () => json(200, { configured: true, secret_key_configured: true, webhook_secret_configured: true, links: [{ plan_code: "starter", period: "month", url, amount: 2000, currency: "usd", livemode: false, return_url_ok: true }] }),
    "PUT /api/v1/admin/plans/starter/payment-links/month": () => json(400, { code: "payment_link_not_one_time", fields: ["url"] }),
  });
  renderAt("/plans");
  const row = (await screen.findByText("Starter")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: zh("payments.configureMonth") }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: zh("common.save") }));
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  expect(await within(dialog).findByText(zh("err.payment_link_not_one_time"))).toBeInTheDocument();
  expect(within(row).getByText(url)).toBeInTheDocument();
  expect(within(dialog).getByLabelText(zh("payments.url"))).toHaveValue(url);
});

const unpaidOrder = { id: 1, tenant_id: 2, applicant_user_id: 7, plan_code: "kinder", period: "month", amount: 1000, currency: "thb", livemode: true, status: "confirming", stripe_session_id: "cs_unpaid", created_at: "2026-12-10T00:00:00Z" };

it.each(["cancelled", "needs_attention"])("retains customer cancellation identity in %s records", async status => {
  signedIn({ "GET /api/v1/admin/payment-orders": () => json(200, [{ ...unpaidOrder, status, cancelled_at: "2026-12-10T01:00:00Z", cancelled_by_user_id: 7, cancellation_source: "customer", reason: status === "needs_attention" ? "cancelled_payment" : null }]) });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  expect(await screen.findByText(/取消客户: 7/)).toBeInTheDocument();
  if (status === "cancelled") expect(screen.getByText("已取消（客户取消）")).toBeInTheDocument();
  expect(screen.queryByText(/取消管理员:/)).not.toBeInTheDocument();
});

it("cancels an unpaid order only after confirmation", async () => {
  const order = { ...unpaidOrder };
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, [order]),
    "POST /api/v1/admin/payment-orders/1/cancel": () => { Object.assign(order, { status: "cancelled", cancelled_at: "2026-12-10T01:00:00Z", cancelled_by_admin_id: 42 }); return json(200, order); },
  });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  await userEvent.click(screen.getByRole("button", { name: "取消订单" }));
  expect(backend.count("POST /api/v1/admin/payment-orders/1/cancel")).toBe(0);
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  expect(await screen.findByText("已取消")).toBeInTheDocument();
  expect(await screen.findByText(/客户可返回套餐/)).toBeInTheDocument();
  expect(screen.getByText(/取消管理员: 42/)).toBeInTheDocument();
  expect(backend.count("POST /api/v1/admin/payment-orders/1/cancel")).toBe(1);
  await userEvent.click(screen.getByRole("combobox", { name: zh("payments.status") }));
  await userEvent.click(await screen.findByText("已取消", { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(backend.calls.some(r => new URL(r.url).search === "?status=cancelled")).toBe(true));
  expect(screen.getByText("cs_unpaid")).toBeInTheDocument();
});

it("prevents duplicate cancellation while pending", async () => {
  let release!: () => void;
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, [unpaidOrder]),
    "POST /api/v1/admin/payment-orders/1/cancel": async () => { await new Promise<void>(r => { release = r; }); return json(409, { code: "payment_cancel_processing" }); },
  });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  const cancel = screen.getByRole("button", { name: "取消订单" });
  await userEvent.click(cancel);
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  await waitFor(() => expect(cancel).toHaveClass("ant-btn-loading"));
  await userEvent.click(cancel);
  expect(backend.count("POST /api/v1/admin/payment-orders/1/cancel")).toBe(1);
  await act(async () => release());
});

it.each([
  { paid_at: "2026-12-10T01:00:00Z" }, { subscription_id: 1 },
  { status: "activated" }, { status: "resolved" }, { status: "cancelled" },
  { status: "needs_attention", cancelled_at: "2026-12-10T01:00:00Z" },
])("disables cancellation for known paid or terminal orders %j", async (extra) => {
  signedIn({ "GET /api/v1/admin/payment-orders": () => json(200, [{ ...unpaidOrder, ...extra }]) });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  expect(screen.getByRole("button", { name: "取消订单" })).toBeDisabled();
});

it.each(["payment_cancel_not_allowed", "payment_cancel_processing", "payment_cancel_unconfirmed", "payments_unavailable"] as const)("keeps the order unchanged when cancellation is rejected: %s", async (code) => {
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, [unpaidOrder]),
    "POST /api/v1/admin/payment-orders/1/cancel": () => json(code === "payments_unavailable" ? 503 : 409, { code }),
  });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  await userEvent.click(screen.getByRole("button", { name: "取消订单" }));
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  expect(await screen.findByText(zh(`err.${code}`))).toBeInTheDocument();
  expect(screen.getByText(zh("payments.status.confirming"))).toBeInTheDocument();
  expect(screen.queryByText("已取消")).not.toBeInTheDocument();
  expect(backend.count("POST /api/v1/admin/payment-orders/1/cancel")).toBe(1);
});

it("retries cancellation after a closure failure", async () => {
  const order = { ...unpaidOrder };
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, [order]),
    "POST /api/v1/admin/payment-orders/1/cancel": () => {
      if (backend.count("POST /api/v1/admin/payment-orders/1/cancel") === 1) return json(503, { code: "payments_unavailable" });
      Object.assign(order, { status: "cancelled", cancelled_at: "2026-12-10T01:00:00Z", cancelled_by_admin_id: 42 });
      return json(200, order);
    },
  });
  renderAt("/payment-orders");
  await screen.findByText("cs_unpaid");
  for (let i = 0; i < 2; i++) {
    const cancel = screen.getByRole("button", { name: /取消订单$/ });
    await waitFor(() => expect(cancel).not.toHaveClass("ant-btn-loading"));
    await userEvent.click(cancel);
    await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
    if (i === 0) await screen.findByText(zh("err.payments_unavailable"));
  }
  expect(await screen.findByText("已取消")).toBeInTheDocument();
});

it("filters manual payment orders by status (FR-SYS-187)", async () => {
  const order = { id: 1, tenant_id: null, applicant_user_id: null, plan_code: null, period: null, amount: 2000, currency: "usd", livemode: false, status: "needs_attention", reason: "amount_mismatch", stripe_session_id: "cs_manual", created_at: "2026-12-10T00:00:00Z" };
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": (r) => json(200, new URL(r.url).searchParams.get("status") === "needs_attention" ? [order] : [order, { ...order, id: 2, status: "activated", reason: null, stripe_session_id: "cs_activated" }]),
  });
  renderAt("/payment-orders");
  await screen.findByText("cs_activated");
  await userEvent.click(screen.getByRole("combobox", { name: zh("payments.status") }));
  await userEvent.click(await screen.findByText(zh("payments.status.needs_attention"), { selector: ".ant-select-item-option-content" }));
  await waitFor(() => expect(screen.queryByText("cs_activated")).not.toBeInTheDocument());
  expect(screen.getByText("cs_manual")).toBeInTheDocument();
  expect(screen.getByText(zh("payments.reason.amount_mismatch"))).toBeInTheDocument();
  expect(backend.calls.some((r) => new URL(r.url).search === "?status=needs_attention")).toBe(true);
});

it("rechecks and resolves a manual payment with required note (FR-SYS-187)", async () => {
  const order = { id: 1, tenant_id: null, applicant_user_id: null, plan_code: null, period: null, amount: 2000, currency: "usd", livemode: false, stripe_session_id: "cs_test", payment_intent_id: "pi_test", status: "needs_attention", reason: "unknown_reference", created_at: "2026-12-10T00:00:00Z" };
  const backend = signedIn({
    "GET /api/v1/admin/payment-orders": () => json(200, [order]),
    "POST /api/v1/admin/payment-orders/1/recheck": () => json(200, order),
    "POST /api/v1/admin/payment-orders/1/resolve": async (r) => { Object.assign(order, { status: "resolved", resolution_note: (await r.json()).note }); return json(200, order); },
  });
  renderAt("/payment-orders");
  expect(await screen.findByText("cs_test")).toBeInTheDocument();
  await userEvent.click(screen.getByRole("button", { name: zh("payments.recheck") }));
  await waitFor(() => expect(backend.count("POST /api/v1/admin/payment-orders/1/recheck")).toBe(1));
  await userEvent.click(screen.getByRole("button", { name: zh("payments.resolve") }));
  const dialog = await screen.findByRole("dialog");
  await userEvent.click(within(dialog).getByRole("button", { name: zh("common.save") }));
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  expect(backend.count("POST /api/v1/admin/payment-orders/1/resolve")).toBe(0);
  await within(dialog).findByText(zh("payments.noteRequired"));
  const save = within(dialog).getByRole("button", { name: /保存/ });
  await waitFor(() => expect(save).not.toHaveClass("ant-btn-loading"));
  await userEvent.type(within(dialog).getByLabelText(zh("payments.note")), "已在 Stripe 退款");
  await userEvent.click(save);
  await userEvent.click(await screen.findByRole("button", { name: zh("common.confirm") }));
  expect(await screen.findByText(zh("payments.status.resolved"))).toBeInTheDocument();
});
