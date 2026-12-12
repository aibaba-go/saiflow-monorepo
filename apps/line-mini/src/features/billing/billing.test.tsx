import { act, screen, waitFor, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { Route, Routes } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";

import { translate } from "../../i18n";
import { useLanguage } from "../../stores/language";
import { fakeLiff } from "../../test/fakeLiff";
import { GUEST, ORG, PERSONAL, signedIn, USER } from "../../test/fixtures";
import { json, mockApi } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { configureAuth } from "../auth/session";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { formatTHB } from "./money";
import type { Usage } from "../tenants/reportTab";
import { applicableAction, type CatalogPlan } from "./planRules";
import { PaymentReturnPage } from "./PaymentReturnPage";
import { PlansPage } from "./PlansPage";

const userEvent = userEventLib.setup({ pointerEventsCheck: 0 });
const t = (k: Parameters<typeof translate>[1]) => translate("en", k);

const CATALOG: CatalogPlan[] = [
  { code: "kinder", monthly_quota: 1000, member_limit: 1, tenant_kind: "personal", monthly_price: null, yearly_price: "888.00", payments: [] },
  { code: "starter", monthly_quota: 5000, member_limit: 2, tenant_kind: "organization", monthly_price: "599.00", yearly_price: "5990.00", payments: [] },
  { code: "intermediate", monthly_quota: 10000, member_limit: 5, tenant_kind: "organization", monthly_price: null, yearly_price: null, payments: [] },
  { code: "advance", monthly_quota: 100000, member_limit: null, tenant_kind: "organization", monthly_price: null, yearly_price: null, payments: [] },
];
const usage = (code: string | null, active: boolean): Usage => ({
  active,
  payments: [],
  plan: code ? { code: code as NonNullable<Usage["plan"]>["code"], period: "month", starts_at: "2026-11-01T00:00:00Z", ends_at: "2026-12-01T00:00:00Z" } : null,
  final_ends_at: code && active ? "2026-12-01T00:00:00Z" : null,
  month: { month: "2026-11-01", quota: 5000, used: 0, remaining: 5000 },
  free: { remaining: 0, expires_at: null, paused: false },
});
const OWNER_ORG = { ...ORG, is_owner: true, role: null, permissions: [] };

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().choose(null);
});

describe("money (A12)", () => {
  it("formats THB prices", () => {
    expect(formatTHB("5990.00", t)).toBe("5,990");
    expect(formatTHB("599.50", t)).toBe("599.50");
    expect(formatTHB("100000.00", t)).toBe("100,000");
    expect(formatTHB(null, t)).toBe("Contact us");
  });
});

describe("plan rules (FR-SYS-053, PRD §4.9)", () => {
  const plan = (code: string) => CATALOG.find((p) => p.code === code)!;
  it("personal: Kinder only", () => {
    expect(applicableAction(plan("kinder"), "personal", usage("kinder", true), true)).toBe("renew");
    expect(applicableAction(plan("starter"), "personal", usage("kinder", true), true)).toBeNull();
    expect(applicableAction(plan("kinder"), "personal", usage("kinder", false), true)).toBe("apply");
  });
  it("organization on an active Intermediate: no lower tier (053-03)", () => {
    const u = usage("intermediate", true);
    expect(applicableAction(plan("kinder"), "organization", u, true)).toBeNull();
    expect(applicableAction(plan("starter"), "organization", u, true)).toBeNull();
    expect(applicableAction(plan("intermediate"), "organization", u, true)).toBe("renew");
    expect(applicableAction(plan("advance"), "organization", u, true)).toBe("apply");
  });
  it("organization expired or never subscribed: any tier from Starter", () => {
    for (const u of [usage("advance", false), usage(null, false)]) {
      expect(applicableAction(plan("kinder"), "organization", u, true)).toBeNull();
      expect(applicableAction(plan("starter"), "organization", u, true)).toBe("apply");
    }
  });
  it("guests and members without plan_apply: nothing", () => {
    expect(applicableAction(plan("kinder"), "guest", usage("kinder", true), true)).toBeNull();
    expect(applicableAction(plan("advance"), "organization", usage(null, false), false)).toBeNull();
  });
});

function plansApi(over: Record<string, (r: Request) => Response | Promise<Response>> = {}) {
  return mockApi({
    "GET /api/v1/billing/plans": () => json(200, CATALOG),
    "GET /api/v1/billing/usage": () => json(200, usage("starter", true)),
    "GET /api/v1/billing/applications": () => json(200, []),
    "GET /api/v1/billing/payments": () => json(200, []),
    ...over,
  });
}

const card = (name: string) => screen.getByRole("heading", { name }).closest("[data-plan]") as HTMLElement;

it("shows the continuous renewal expiry when opening LINE plans", async () => {
  plansApi({ "GET /api/v1/billing/usage": () => json(200, {
    ...usage("kinder", true), final_ends_at: "2027-01-21T03:00:00Z",
  }) });
  signedIn(USER, [PERSONAL]);
  renderWithProviders(<PlansPage />, { route: "/plans" });
  expect(await screen.findByText(/valid until 2027-01-21/i)).toBeInTheDocument();
  expect(screen.queryByText(/valid until 2026-12-01/i)).not.toBeInTheDocument();
});

it("polls a pending LINE payment and scopes the result to the selected workspace", async () => {
  const route = "GET /api/v1/billing/payments/result";
  const order = { id: 1, plan_code: "starter", period: "month", amount: 2000, currency: "usd", livemode: false, subscription_ends_at: "2027-12-10T00:00:00Z" };
  const api = mockApi({
    [route]: (req) => req.headers.get("X-Tenant-Id") === "5"
      ? json(200, { ...order, status: api.count(route) === 1 ? "pending" : "activated" })
      : json(404, { code: "not_found" }),
  });
  signedIn(USER, [PERSONAL, OWNER_ORG]);
  useTenantChoice.getState().choose(5);
  renderWithProviders(<PaymentReturnPage />, { route: "/billing/return?session_id=cs_test_result" });
  expect(await screen.findByText(t("payments.confirming"))).toBeInTheDocument();
  expect(await screen.findByText(t("payments.status.activated"), {}, { timeout: 4000 })).toBeInTheDocument();
  await act(async () => useTenantChoice.getState().choose(null));
  expect(await screen.findByText(t("payments.notFound"))).toBeInTheDocument();
  expect(screen.queryByText(t("payments.status.activated"))).not.toBeInTheDocument();
  expect(api.calls.map((req) => [req.method, req.headers.get("X-Tenant-Id"), new URL(req.url).searchParams.get("session_id")])).toEqual([
    ["GET", "5", "cs_test_result"], ["GET", "5", "cs_test_result"], ["GET", null, "cs_test_result"],
  ]);
});

it.each([false, true])("stops waiting when payment becomes cancelled (direct=%s)", async (direct) => {
  const path = "GET /api/v1/billing/payments/result";
  const api = mockApi({ [path]: () => json(200, { id: 1, plan_code: "kinder", period: "month", amount: 1000, currency: "thb", livemode: true, status: !direct && api.count(path) === 1 ? "confirming" : "cancelled", subscription_ends_at: null }) });
  signedIn(USER, [PERSONAL]);
  renderWithProviders(<PaymentReturnPage />, { route: "/billing/return?session_id=cs_cancelled" });
  if (!direct) await screen.findByText(t("payments.confirming"));
  expect(await screen.findByText("Cancelled", {}, { timeout: 4000 })).toBeInTheDocument();
  expect(screen.getByText(/subscription and quota are unchanged/)).toBeInTheDocument();
  const count = api.count(path);
  await act(async () => { await new Promise(r => window.setTimeout(r, 4200)); });
  expect(api.count(path)).toBe(count);
  expect(api.calls.filter(r => r.method === "POST")).toHaveLength(0);
  expect(api.count("GET /api/v1/billing/usage")).toBe(0);
}, 10000);

it("returns to plans without creating a payment and creates a new order only after confirming again", async () => {
  const option = { plan_code: "kinder", period: "month", amount: 1000, currency: "thb", livemode: true };
  const api = plansApi({
    "GET /api/v1/billing/plans": () => json(200, CATALOG.map(p => p.code === "kinder" ? { ...p, monthly_price: "10.00", payments: [option] } : p)),
    "GET /api/v1/billing/usage": () => json(200, usage("kinder", false)),
    "GET /api/v1/billing/payments/result": () => json(200, { ...option, id: 1, status: "cancelled" }),
    "GET /api/v1/billing/payments": () => json(200, [{ ...option, id: 1, status: "cancelled", created_at: "2026-12-10T00:00:00Z" }]),
    "POST /api/v1/billing/payments": () => json(201, { order: { id: 2 }, payment_url: "http://127.0.0.1:55180/checkout?client_reference_id=new-reference" }),
  });
  const liff = fakeLiff();
  configureAuth({ liff, search: "", liffTimeoutMs: 0, logoutTimeoutMs: 0, navigate: () => {}, currentPath: () => "/plans", onIdentityChange: () => {} });
  signedIn(USER, [PERSONAL]);
  renderWithProviders(<Routes><Route path="/billing/return" element={<PaymentReturnPage />} /><Route path="/plans" element={<PlansPage />} /></Routes>, { route: "/billing/return?session_id=cs_cancelled" });
  await screen.findByText("Cancelled");
  await userEvent.click(screen.getByRole("link", { name: t("payments.plans") }));
  await screen.findByRole("link", { name: t("payments.viewOrders") });
  expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();
  expect(screen.queryByText(/New expiry date/)).not.toBeInTheDocument();
  expect(api.calls.filter(r => r.method === "POST")).toHaveLength(0);
  await userEvent.click(within(card("Kinder")).getByRole("button", { name: "Open plan" }));
  await userEvent.click(await screen.findByRole("option", { name: "Monthly" }));
  expect(api.count("POST /api/v1/billing/payments")).toBe(0);
  await userEvent.click(await screen.findByRole("button", { name: "Continue to Stripe" }));
  await waitFor(() => expect(liff.openWindow).toHaveBeenCalledExactlyOnceWith({ url: "http://127.0.0.1:55180/checkout?client_reference_id=new-reference", external: true }));
  expect(await api.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "kinder", period: "month" }]);
  expect(api.count("POST /api/v1/billing/applications")).toBe(0);
  expect(screen.queryByText(t("plans.received"))).not.toBeInTheDocument();
});

it("isolates cancelled results across tenants", async () => {
  mockApi({ "GET /api/v1/billing/payments/result": r => r.headers.get("X-Tenant-Id") === "5" ? json(200, { id: 1, status: "cancelled", plan_code: "starter", period: "month", amount: 2000, currency: "usd" }) : json(404, { code: "not_found" }) });
  signedIn(USER, [PERSONAL, OWNER_ORG]);
  useTenantChoice.getState().choose(5);
  renderWithProviders(<PaymentReturnPage />, { route: "/billing/return?session_id=cs_cancelled" });
  await screen.findByText("Cancelled");
  await act(async () => useTenantChoice.getState().choose(null));
  expect(await screen.findByText(t("payments.notFound"))).toBeInTheDocument();
  expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();
});

describe("plans page (FR-SYS-053)", () => {
  it("blocks a priced period without Stripe instead of submitting an application", async () => {
    const api = plansApi();
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByRole("heading", { name: "Starter" });
    await userEvent.click(within(card("Starter")).getByRole("button", { name: "Renew" }));
    await userEvent.click(await screen.findByRole("option", { name: "Monthly" }));
    expect(await screen.findByText("Online payment is unavailable for this period.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Submit offline application" })).not.toBeInTheDocument();
    expect(api.count("POST /api/v1/billing/applications")).toBe(0);
  });
  it.each([['month', 'Monthly'], ['year', 'Yearly']] as const)("creates only a %s payment and opens the returned URL in LINE", async (period, label) => {
    const stripe = { plan_code: "starter", period, amount: 2000, currency: "usd", livemode: false };
    const api = plansApi({
      "GET /api/v1/billing/plans": () => json(200, CATALOG.map(p => p.code === "starter" ? { ...p, payments: [stripe] } : p)),
      "POST /api/v1/billing/payments": () => json(201, { payment_url: "http://127.0.0.1:55180/checkout" }),
    });
    const liff = fakeLiff();
    configureAuth({ liff, search: "", liffTimeoutMs: 0, logoutTimeoutMs: 0, navigate: () => {}, currentPath: () => "/plans", onIdentityChange: () => {} });
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByRole("heading", { name: "Starter" });
    await userEvent.click(within(card("Starter")).getByRole("button", { name: "Renew" }));
    await userEvent.click(await screen.findByRole("option", { name: label }));
    expect(await screen.findByText(/\$20\.00 USD · Test payment/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Continue to Stripe" }));
    await waitFor(() => expect(liff.openWindow).toHaveBeenCalledExactlyOnceWith({ url: "http://127.0.0.1:55180/checkout", external: true }));
    expect(await api.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "starter", period }]);
    expect(api.count("POST /api/v1/billing/applications")).toBe(0);
    expect(screen.queryByText(t("plans.received"))).not.toBeInTheDocument();
  });

  it("does not fall back to an application when Stripe order creation is rejected", async () => {
    const option = { plan_code: "starter", period: "month", amount: 2000, currency: "usd", livemode: false };
    const api = plansApi({
      "GET /api/v1/billing/plans": () => json(200, CATALOG.map(p => p.code === "starter" ? { ...p, yearly_price: null, payments: [option, { ...option, period: "year" }] } : p)),
      "POST /api/v1/billing/payments": () => json(409, { code: "payment_unavailable" }),
    });
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByRole("heading", { name: "Starter" });
    await userEvent.click(within(card("Starter")).getByRole("button", { name: "Renew" }));
    await userEvent.click(await screen.findByRole("option", { name: "Yearly" }));
    expect(await screen.findByRole("button", { name: "Submit offline application" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Cancel" }));
    await userEvent.click(within(card("Starter")).getByRole("button", { name: "Renew" }));
    await userEvent.click(await screen.findByRole("option", { name: "Monthly" }));
    await userEvent.click(await screen.findByRole("button", { name: "Continue to Stripe" }));
    expect(await screen.findByText(t("err.payment_unavailable"))).toBeInTheDocument();
    expect(await api.bodies("POST /api/v1/billing/payments")).toEqual([{ plan_code: "starter", period: "month" }]);
    expect(api.count("POST /api/v1/billing/applications")).toBe(0);
    expect(screen.queryByText(t("plans.received"))).not.toBeInTheDocument();
  });

  it("does not submit a previous workspace's confirmation or keep its payment history", async () => {
    const option = { plan_code: "starter", period: "month", amount: 2000, currency: "usd", livemode: false };
    const api = plansApi({
      "GET /api/v1/billing/plans": () => json(200, CATALOG.map(p => p.code === "starter" ? { ...p, payments: [option] } : p)),
      "GET /api/v1/billing/payments": (req) => json(200, req.headers.get("X-Tenant-Id") === "5" ? [{ ...option, id: 1, status: "activated", created_at: "2026-12-10T00:00:00Z", subscription_ends_at: "2027-12-10T00:00:00Z" }] : []),
    });
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    expect(await screen.findByRole("link", { name: t("payments.viewOrders") })).toBeInTheDocument();
    await userEvent.click(within(card("Starter")).getByRole("button", { name: "Renew" }));
    await userEvent.click(await screen.findByRole("option", { name: "Monthly" }));
    await screen.findByRole("button", { name: "Continue to Stripe" });
    await act(async () => useTenantChoice.getState().choose(null));
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
    await waitFor(() => expect(api.calls.some(req => new URL(req.url).pathname === "/api/v1/billing/payments" && !req.headers.get("X-Tenant-Id"))).toBe(true));
    expect(screen.queryByText("New expiry date: 2027-12-10")).not.toBeInTheDocument();
    expect(api.count("POST /api/v1/billing/payments")).toBe(0);
    expect(api.count("POST /api/v1/billing/applications")).toBe(0);
  });

  it("links back to home, for guests too (there is no tab bar here)", async () => {
    plansApi();
    signedIn(GUEST, []);
    renderWithProviders(
      <Routes>
        <Route path="/plans" element={<PlansPage />} />
        <Route path="/" element={<div>home page</div>} />
      </Routes>,
      { route: "/plans" },
    );
    const back = await screen.findByRole("link", { name: "Back to home" });
    expect(back).toHaveAttribute("href", "/");
    await userEvent.click(back);
    expect(await screen.findByText("home page")).toBeInTheDocument();
  });

  it("shows prices or contact us (053-05)", async () => {
    plansApi();
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByText("Advance");
    expect(within(card("Kinder")).getByText("888 / year")).toBeInTheDocument();
    expect(within(card("Starter")).getByText("599 / month")).toBeInTheDocument();
    expect(within(card("Starter")).getByText("5,990 / year")).toBeInTheDocument();
    expect(within(card("Intermediate")).getByText("Contact us")).toBeInTheDocument();
    expect(within(card("Advance")).getByText("Contact us")).toBeInTheDocument();
    expect(within(card("Starter")).getByText("Current plan")).toBeInTheDocument();
    // an organization owner cannot pick Kinder: the card says why instead of showing a button
    expect(within(card("Kinder")).getByText("Not available for this workspace")).toBeInTheDocument();
    expect(within(card("Kinder")).queryByRole("button")).toBeNull();
    expect(within(card("Starter")).getByRole("button", { name: "Renew" })).toBeInTheDocument();
  });

  it("applies with confirmation, then shows the pending banner (053-02)", async () => {
    let apps: unknown[] = [];
    const api = plansApi({
      "GET /api/v1/billing/applications": () => json(200, apps),
      "POST /api/v1/billing/applications": () => {
        apps = [
          {
            id: 1, tenant_id: 5, applicant_user_id: 7, plan_code: "intermediate", period: "month",
            note: null, status: "pending", reject_reason: null, created_at: "2026-11-05T03:00:00Z",
            decided_at: null, subscription_id: null,
          },
        ];
        return json(201, apps[0]);
      },
    });
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByText("Intermediate");
    await userEvent.click(within(card("Intermediate")).getByRole("button", { name: "Open plan" }));
    await userEvent.click(await screen.findByRole("option", { name: "Monthly" }));
    expect(await screen.findByText("Apply for Intermediate (monthly)?")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Submit offline application" }));
    expect(
      await screen.findByText("Your application has been received. We will contact you soon."),
    ).toBeInTheDocument();
    expect(await api.bodies("POST /api/v1/billing/applications")).toEqual([
      { plan_code: "intermediate", period: "month" },
    ]);
    // the received notice is modal (the page behind is hidden from assistive tech): close it
    await userEvent.click(screen.getByRole("button", { name: "OK" }));
    expect(await screen.findByText(/Intermediate \(monthly\) · in review/)).toBeInTheDocument();
    expect(within(card("Advance")).getByRole("button", { name: "Open plan" })).toBeDisabled();
  });

  it("a guest sees the offline note and no buttons; a member without plan_apply too (053-04)", async () => {
    plansApi({ "GET /api/v1/billing/usage": () => json(200, usage("kinder", true)) });
    signedIn(GUEST, []);
    const { unmount } = renderWithProviders(<PlansPage />);
    expect(await screen.findByText(t("plans.guestNote"))).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Open plan|Renew/ })).toBeNull();
    unmount();
    plansApi();
    signedIn(USER, [PERSONAL, ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByText("Advance");
    expect(screen.queryByRole("button", { name: /Open plan|Renew/ })).toBeNull();
  });

  it("sends one application on a double tap", async () => {
    let release!: () => void;
    const api = plansApi({
      "POST /api/v1/billing/applications": () =>
        new Promise<Response>((r) => (release = () => r(json(201, {})))),
    });
    signedIn(USER, [PERSONAL, OWNER_ORG]);
    useTenantChoice.getState().choose(5);
    renderWithProviders(<PlansPage />);
    await screen.findByText("Advance");
    await userEvent.click(within(card("Advance")).getByRole("button", { name: "Open plan" }));
    await userEvent.click(await screen.findByRole("option", { name: "Yearly" }));
    const confirm = await screen.findByRole("button", { name: "Submit offline application" });
    await userEvent.click(confirm);
    await userEvent.click(confirm).catch(() => {});
    release();
    await waitFor(() => expect(api.count("POST /api/v1/billing/applications")).toBe(1));
  });
});
