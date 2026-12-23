import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { demoDashboardsAllowed } from "../config";
import { selected } from "../layout/AppLayout";
import { useLanguage } from "../stores/language";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { en, renderAt, signedIn } from "../test/app";
import { GUEST, ORG, PERSONAL } from "../test/fixtures";
import { json, mockApi } from "../test/mockApi";

const DEMO_LABELS = ["nav.demoOverview", "nav.demoExpense", "nav.demoSales"] as const;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  useTenantChoice.getState().reset();
  useLanguage.getState().setLang("en");
});
afterEach(() => vi.unstubAllEnvs());

async function menuLabels() {
  const menu = await screen.findByRole("menu");
  return within(menu).getAllByRole("link").map((a) => a.getAttribute("aria-label"));
}

describe("demo dashboards flag (FR-SYS-201)", () => {
  it("only the exact value on opens the dashboards", () => {
    expect(demoDashboardsAllowed("on")).toBe(true);
    for (const v of [undefined, "", "off", "1", "true", "ON"]) expect(demoDashboardsAllowed(v)).toBe(false);
  });

  it("flag off: no menu entries, the address is not found, home unchanged (AC-FR-SYS-201-01)", async () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "off");
    signedIn();
    renderAt("/dashboard/expense");
    expect(await screen.findByText(en("common.notFound"))).toBeInTheDocument();
    const labels = await menuLabels();
    for (const k of DEMO_LABELS) expect(labels).not.toContain(en(k));
    expect(labels).toContain(en("nav.home"));
  });

  it("flag on: a personal user and a data_browse-only member see and open them (AC-FR-SYS-201-02)", async () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
    signedIn();
    renderAt("/dashboard/sales");
    expect(await screen.findByTestId("page-demo-sales")).toBeInTheDocument();
    const labels = await menuLabels();
    // right after Home, in this order
    const home = labels.indexOf(en("nav.home"));
    expect(labels.slice(home + 1, home + 4)).toEqual(DEMO_LABELS.map((k) => en(k)));
  });

  it("flag on: a member with only data_browse sees the entries too (AC-FR-SYS-201-02)", async () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
    localStorage.setItem("saiflow.pc.tenant.7", "5");
    useTenantChoice.getState().reset();
    signedIn({}, { tenants: [PERSONAL, { ...ORG, permissions: ["data_browse"] }] });
    renderAt("/dashboard");
    expect(await screen.findByTestId("page-demo-overview")).toBeInTheDocument();
    const menu = await screen.findByRole("menu");
    await waitFor(() => expect(within(menu).queryByText(en("nav.upload"))).not.toBeInTheDocument());
    const labels = await menuLabels();
    for (const k of DEMO_LABELS) expect(labels).toContain(en(k));
  });

  it("flag on: a guest has no entries and opening the address asks to log in (AC-FR-SYS-201-02)", async () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
    mockApi({
      "GET /api/v1/me": () => json(200, GUEST),
      "GET /api/v1/billing/usage": () => json(200, {}),
      "GET /api/v1/ocr/jobs": () => json(200, { items: [], total: 0 }),
      "GET /api/v1/files/pending": () => json(200, []),
    });
    renderAt("/dashboard/expense");
    expect(await screen.findByRole("button", { name: en("login.button") })).toBeInTheDocument();
    expect(screen.queryByTestId("page-demo-expense")).not.toBeInTheDocument();
  });

  it("flag on: a guest's menu has no dashboard entries (AC-FR-SYS-201-02)", async () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
    mockApi({
      "GET /api/v1/me": () => json(200, GUEST),
      "GET /api/v1/billing/usage": () => json(200, {}),
      "GET /api/v1/ocr/jobs": () => json(200, { items: [], total: 0 }),
      "GET /api/v1/files/pending": () => json(200, []),
    });
    renderAt("/upload");
    const labels = await menuLabels();
    expect(labels).toContain(en("nav.upload"));
    for (const k of DEMO_LABELS) expect(labels).not.toContain(en(k));
  });

  it("selects the matching menu item for each dashboard address", () => {
    vi.stubEnv("VITE_DEMO_DASHBOARDS", "on");
    expect(selected("/dashboard")).toBe("demoOverview");
    expect(selected("/dashboard/expense")).toBe("demoExpense");
    expect(selected("/dashboard/sales")).toBe("demoSales");
    expect(selected("/")).toBe("home");
  });

  it("keeps the personal tenant's menu free of the entries when the flag is unset", async () => {
    signedIn({}, { tenants: [PERSONAL] });
    renderAt("/upload");
    const labels = await menuLabels();
    for (const k of DEMO_LABELS) expect(labels).not.toContain(en(k));
  });
});
