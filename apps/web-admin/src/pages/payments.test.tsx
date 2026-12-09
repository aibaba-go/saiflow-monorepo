import { screen, waitFor, within } from "@testing-library/react";
import { beforeEach, expect, it } from "vitest";

import { useLanguage } from "../stores/language";
import { renderAt, signedIn, userEvent, zh } from "../test/admin";
import { json } from "../test/mockApi";

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("zh");
});

it("configures and clears a monthly link and shows return warning (FR-SYS-186)", async () => {
  const link = { plan_code: "starter", period: "month", url: "https://buy.stripe.com/4gMdR99prgJd2cx0h0aVa01", amount: 2000, currency: "usd", livemode: false, return_url_ok: false };
  const backend = signedIn({
    "GET /api/v1/admin/plans": () => json(200, [{ code: "starter", monthly_quota: 3000, member_limit: 5, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00" }]),
    "GET /api/v1/admin/payment-links": () => json(200, { configured: true, secret_key_configured: true, webhook_secret_configured: true, links: [link] }),
    "PUT /api/v1/admin/plans/starter/payment-links/month": () => json(200, { link: null }),
  });
  renderAt("/plans");
  const row = (await screen.findByText("Starter")).closest("tr")!;
  await userEvent.click(within(row).getByRole("button", { name: zh("payments.configureMonth") }));
  const dialog = await screen.findByRole("dialog");
  expect(dialog).toHaveTextContent(zh("payments.returnWarning"));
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
