import { act, screen, waitFor, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { beforeEach, expect, it } from "vitest";

import { signedIn, USER, PERSONAL, ORG } from "../../test/fixtures";
import { mockApi, json } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { useLanguage } from "../../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { configureAuth } from "../auth/session";
import { fakeLiff } from "../../test/fakeLiff";
import { OrdersPage } from "./OrdersPage";

const user = userEventLib.setup({ pointerEventsCheck: 0 });
const pending = { id: 71, plan_code: "kinder", period: "year", amount: 2000, currency: "usd", livemode: false, status: "pending", created_at: new Date().toISOString(), payment_deadline: new Date(Date.now() + 3600000).toISOString(), can_resume: true, can_cancel: true };

beforeEach(() => {
  localStorage.clear();
  useLanguage.getState().setLang("en");
  useTenantChoice.getState().choose(null);
  signedIn(USER, [PERSONAL]);
});

it("resumes the original order using LINE external browser", async () => {
  const liff = fakeLiff();
  configureAuth({ liff, search: "", liffTimeoutMs: 0, logoutTimeoutMs: 0, navigate: () => {}, currentPath: () => "/orders", onIdentityChange: () => {} });
  const api = mockApi({
    "GET /api/v1/billing/payments": () => json(200, [pending]),
    "POST /api/v1/billing/payments/71/resume": () => json(200, { order: pending, payment_url: "http://127.0.0.1:55180/checkout?client_reference_id=original" }),
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const card = await screen.findByRole("listitem");
  await user.click(within(card).getByRole("button", { name: "Continue payment" }));
  await waitFor(() => expect(liff.openWindow).toHaveBeenCalledExactlyOnceWith({ url: "http://127.0.0.1:55180/checkout?client_reference_id=original", external: true }));
  expect(api.count("POST /api/v1/billing/payments")).toBe(0);
});

it("blocks duplicate actions shared by the reminder and order card", async () => {
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const api = mockApi({
    "GET /api/v1/billing/payments": () => json(200, [pending]),
    "POST /api/v1/billing/payments/71/resume": async () => { await held; return json(200, { order: pending, payment_url: null }); },
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  await screen.findByRole("listitem");
  const buttons = screen.getAllByRole("button", { name: "Continue payment" });
  await user.click(buttons[0]!);
  await waitFor(() => expect(api.count("POST /api/v1/billing/payments/71/resume")).toBe(1));
  expect(buttons[1]).toBeDisabled();
  release();
});

it("places pending orders first and shows no payment actions while confirming", async () => {
  mockApi({ "GET /api/v1/billing/payments": () => json(200, [{ ...pending, id: 72, status: "confirming", can_resume: false, can_cancel: false }, pending]) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  await screen.findAllByText("#71");
  const cards = screen.getAllByRole("listitem");
  expect(cards[0]).toHaveTextContent("#71");
  expect(cards[1]).toHaveTextContent("Do not pay again");
});

it("does not open an old payment URL after switching tenants", async () => {
  const liff = fakeLiff();
  configureAuth({ liff, search: "", liffTimeoutMs: 0, logoutTimeoutMs: 0, navigate: () => {}, currentPath: () => "/orders", onIdentityChange: () => {} });
  signedIn(USER, [PERSONAL, { ...ORG, is_owner: true }]);
  let release!: () => void;
  const held = new Promise<void>(resolve => { release = resolve; });
  const api = mockApi({
    "GET /api/v1/billing/payments": request => json(200, request.headers.get("X-Tenant-Id") ? [] : [pending]),
    "POST /api/v1/billing/payments/71/resume": async () => { await held; return json(200, { order: pending, payment_url: "http://127.0.0.1:55180/checkout?client_reference_id=original" }); },
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const card = await screen.findByRole("listitem");
  await user.click(within(card).getByRole("button", { name: "Continue payment" }));
  await waitFor(() => expect(api.count("POST /api/v1/billing/payments/71/resume")).toBe(1));
  act(() => useTenantChoice.getState().choose(ORG.tenant_id));
  await waitFor(() => expect(screen.queryByText("#71")).not.toBeInTheDocument());
  await act(async () => { release(); await held; });
  expect(liff.openWindow).not.toHaveBeenCalled();
  expect(screen.queryByText("#71")).not.toBeInTheDocument();
});

it("closes cancellation and hides orders when payment permission is lost", async () => {
  signedIn(USER, [PERSONAL, ORG]);
  const api = mockApi({ "GET /api/v1/billing/payments": () => json(200, [pending]) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const card = await screen.findByRole("listitem");
  await user.click(within(card).getByRole("button", { name: "Cancel payment" }));
  await screen.findByRole("button", { name: "Confirm cancellation" });
  act(() => useTenantChoice.getState().choose(ORG.tenant_id));
  await waitFor(() => expect(screen.queryByRole("button", { name: "Confirm cancellation" })).not.toBeInTheDocument());
  expect(screen.queryByText("#71")).not.toBeInTheDocument();
  expect(api.count("GET /api/v1/billing/payments")).toBe(1);
  expect(api.count("POST /api/v1/billing/payments/71/cancel")).toBe(0);
});

it("shows an old pending result as expired without offering payment", async () => {
  mockApi({ "GET /api/v1/billing/payments": () => json(200, [{ ...pending, payment_deadline: new Date(Date.now() - 1000).toISOString() }]) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  expect(await screen.findByRole("listitem")).toHaveTextContent("Expired");
  expect(screen.queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
});

it("shows a retryable error rather than saying there are no orders", async () => {
  mockApi({ "GET /api/v1/billing/payments": () => json(503, { code: "payments_unavailable" }) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  expect((await screen.findAllByRole("alert"))[0]).toHaveTextContent("Stripe is temporarily unavailable");
  expect(screen.queryByText("No payments yet.")).not.toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Reload orders" })).toBeEnabled();
});

it("shows an empty history with a way back to plans", async () => {
  mockApi({ "GET /api/v1/billing/payments": () => json(200, []) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  expect(await screen.findByText("No payments yet.")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Go to Plans" })).toBeInTheDocument();
});

it("shows only a count and navigation for multiple pending payments", async () => {
  mockApi({ "GET /api/v1/billing/payments": () => json(200, [pending, { ...pending, id: 72 }]) });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  expect(await screen.findByText("2 pending payment(s)")).toBeInTheDocument();
  expect(screen.getAllByText("#71")).toHaveLength(1);
  expect(screen.getAllByRole("button", { name: "Continue payment" })).toHaveLength(2);
});

it("confirms cancellation before sending request and updates the card", async () => {
  let cancelled = false;
  const api = mockApi({
    "GET /api/v1/billing/payments": () => json(200, [{ ...pending, status: cancelled ? "cancelled" : "pending", can_resume: !cancelled, can_cancel: !cancelled }]),
    "POST /api/v1/billing/payments/71/cancel": () => { cancelled = true; return json(200, { ...pending, status: "cancelled" }); },
  });
  renderWithProviders(<OrdersPage />, { route: "/orders" });
  const card = await screen.findByRole("listitem");
  expect(screen.getByText("1 pending payment(s)")).toBeInTheDocument();
  await user.click(within(card).getByRole("button", { name: "Cancel payment" }));
  expect(await screen.findByText(/subscription and quota are unchanged/)).toBeInTheDocument();
  expect(api.count("POST /api/v1/billing/payments/71/cancel")).toBe(0);
  await user.click(screen.getByRole("button", { name: "Confirm cancellation" }));
  await screen.findByText("Cancelled");
  expect(screen.queryByRole("button", { name: "Continue payment" })).not.toBeInTheDocument();
});
