import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import type { ReactNode } from "react";
import { vi } from "vitest";

import type { BackendHealth } from "@saiflow/api-client";

import { fetchBackendHealth } from "../services/health";
import { useLanguage } from "../stores/language";
import { signedIn } from "../test/admin";
import { json, mockApi } from "../test/mockApi";
import { HealthPage } from "./HealthPage";

vi.mock("../services/health", () => ({ fetchBackendHealth: vi.fn() }));

function mockHealth(health: BackendHealth) {
  vi.mocked(fetchBackendHealth).mockResolvedValue(health);
}

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

it("shows OK with version", async () => {
  // AC-FR-PLAT-004-02
  mockHealth({ state: "ok", version: "abc" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("Backend: OK (abc)")).toBeInTheDocument();
});

it("shows DEGRADED", async () => {
  // AC-FR-PLAT-004-03
  mockHealth({ state: "degraded", version: "abc" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("Backend: DEGRADED (abc)")).toBeInTheDocument();
});

it("shows UNREACHABLE", async () => {
  // AC-FR-PLAT-004-03
  mockHealth({ state: "unreachable" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("Backend: UNREACHABLE")).toBeInTheDocument();
  expect(screen.queryByText(/Backend: OK/)).toBeNull();
});

it("shows checking while loading", () => {
  vi.mocked(fetchBackendHealth).mockReturnValue(new Promise(() => {}));
  render(<HealthPage />, { wrapper });
  expect(screen.getByText("Backend: checking…")).toBeInTheDocument();
});

it("health page shows sync failures and target status for administrators", async () => {
  useLanguage.getState().setLang("en");
  signedIn({ "GET /api/v1/admin/sync/overview": () => json(200, { enabled: true, total_records: 10, failed: 2, targets: [{ id: 1, name: "PO output", status: "ENABLED", last_check: { ok: false, at: "2026-11-01T00:00:00Z", items: [{ code: "connect", ok: false, detail: "Connection unavailable", fix: null }] } }] }) });
  mockHealth({ state: "ok", version: "abc" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("Failed records: 2")).toBeInTheDocument();
  expect(screen.getByText("PO output")).toBeInTheDocument();
  expect(screen.getByText("Connection unavailable")).toBeInTheDocument();
});

it("anonymous health does not fetch or expose administrator sync overview", async () => {
  const api = mockApi({ "GET /api/v1/admin/me": () => json(401, { code: "unauthenticated" }) });
  mockHealth({ state: "ok", version: "abc" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("Backend: OK (abc)")).toBeInTheDocument();
  expect(api.count("GET /api/v1/admin/sync/overview")).toBe(0);
});

it("shows the page title", async () => {
  mockHealth({ state: "ok", version: "abc" });
  render(<HealthPage />, { wrapper });
  expect(await screen.findByText("SaiFlow Admin")).toBeInTheDocument();
});
