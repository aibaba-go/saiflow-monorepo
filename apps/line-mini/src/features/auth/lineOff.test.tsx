import { screen, waitFor, within } from "@testing-library/react";
import userEventLib from "@testing-library/user-event";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { Shell } from "../../App";
import { lineLoginAllowed } from "../../config";
import { noLineLiff } from "../../services/noLineLiff";
import { useLanguage } from "../../stores/language";
import { useSession } from "../../stores/session";
import { json, mockApi, type MockApi } from "../../test/mockApi";
import { renderWithProviders } from "../../test/render";
import { INTENT_KEY } from "./session";

const sdkInit = vi.fn(() => Promise.resolve());
vi.mock("@line/liff", () => ({
  default: {
    init: () => sdkInit(),
    isLoggedIn: () => false,
    isInClient: () => true,
    login: () => {},
    logout: () => {},
    getIDToken: () => "real-line-token",
    isApiAvailable: () => true,
    shareTargetPicker: () => Promise.resolve(),
    openWindow: () => {},
  },
}));

const userEvent = userEventLib.setup({ pointerEventsCheck: 0 });

const USER = {
  kind: "user",
  user_id: 7,
  tenant_id: 70,
  display_name: "Somchai",
  email: "somchai@example.com",
  email_suggestion: null,
  phone: null,
  avatar_url: null,
  registered: true,
  impersonated: false,
  line_linked: false,
};
const GUEST = { ...USER, kind: "guest", user_id: null, tenant_id: 90, display_name: null, email: null, registered: false };
const PERSONAL = { tenant_id: 70, kind: "personal", name: null, is_owner: true, role: null, permissions: [] };

function guestApi(): MockApi {
  return mockApi({
    "GET /api/v1/me": () => json(200, GUEST),
    "GET /api/v1/me/tenants": () => json(200, [PERSONAL]),
    "POST /api/v1/auth/guest": () => json(200, GUEST),
    "GET /api/v1/billing/usage": () => json(404, { code: "not_found" }),
  });
}

function start(search = "", route = "/my") {
  return renderWithProviders(<Shell liff={noLineLiff()} search={search} liffTimeoutMs={50} logoutTimeoutMs={50} />, {
    route,
  });
}

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  useSession.getState().reset();
  useLanguage.getState().setLang("en");
  sdkInit.mockClear();
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.resetModules();
});

describe("LINE switch (FR-SYS-040)", () => {
  it("is off only for exactly off; unset or anything else keeps LINE on", () => {
    expect(lineLoginAllowed("off")).toBe(false);
    for (const value of [undefined, "", "on", "OFF", "0", "false"]) expect(lineLoginAllowed(value)).toBe(true);
  });

  it("app LIFF is the no-LINE adapter with VITE_LINE_LOGIN=off and never starts the SDK", async () => {
    vi.stubEnv("VITE_LINE_LOGIN", "off");
    vi.resetModules();
    const { appLiff } = await import("../../services/liff");
    const liff = appLiff("liff-id");
    expect(liff.lineLogin).toBe(false);
    await liff.init();
    expect(sdkInit).not.toHaveBeenCalled();
    expect(liff.isLoggedIn()).toBe(false);
    expect(liff.getIDToken()).toBeNull();
    expect(liff.isApiAvailable("shareTargetPicker")).toBe(false);
  });

  it("app LIFF stays the real SDK when the switch is unset", async () => {
    const { appLiff } = await import("../../services/liff");
    const liff = appLiff("liff-id");
    expect(liff.lineLogin).toBeUndefined();
    expect(liff.getIDToken()).toBe("real-line-token");
  });
});

describe("LINE switched off (AC-FR-SYS-040-05)", () => {
  it("enters as a guest and offers only email login, without LINE", async () => {
    const api = guestApi();
    api.set("POST /api/v1/auth/password", () => {
      api.set("GET /api/v1/me", () => json(200, USER));
      return json(200, USER);
    });
    start();
    await userEvent.click(await screen.findByRole("button", { name: "Log in / Register" }));
    const panel = await screen.findByRole("dialog");
    expect(within(panel).getByText("Use the email you registered with.")).toBeInTheDocument();
    expect(screen.getByText("Log in with email to keep your data and use organizations.")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Log in with LINE" })).toBeNull();
    expect(within(panel).queryByRole("button", { name: /Link LINE/ })).toBeNull();
    expect(screen.queryByText("Could not connect to LINE. Please try again.")).toBeNull();

    await userEvent.type(within(panel).getByLabelText("Email"), "somchai@example.com");
    await userEvent.type(within(panel).getByLabelText("Password"), "abcd1234");
    await userEvent.click(within(panel).getByRole("button", { name: "Log in" }));
    expect(await screen.findByText("Somchai")).toBeInTheDocument();
    expect(api.count("POST /api/v1/auth/line")).toBe(0);
  });

  it("opens the login panel from the register entry instead of LINE", async () => {
    guestApi();
    start("?entry=register", "/");
    const panel = await screen.findByRole("dialog");
    expect(within(panel).getByLabelText("Email")).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Log in with LINE" })).toBeNull();
  });

  it("restores an old LINE linking intent as ordinary email login", async () => {
    const api = guestApi();
    sessionStorage.setItem(INTENT_KEY, JSON.stringify({ returnTo: "/my", mode: "link", at: Date.now() }));
    start();
    const panel = await screen.findByRole("dialog");
    expect(within(panel).getByRole("button", { name: "Log in" })).toBeInTheDocument();
    expect(within(panel).queryByRole("button", { name: "Verify and link" })).toBeNull();
    expect(useSession.getState().lineLinkOpen).toBe(false);
    expect(sessionStorage.getItem(INTENT_KEY)).toBeNull();
    expect(api.count("POST /api/v1/auth/line")).toBe(0);
  });

  it("does not offer linking LINE on the profile", async () => {
    mockApi({
      "GET /api/v1/me": () => json(200, USER),
      "GET /api/v1/me/tenants": () => json(200, [PERSONAL]),
      "GET /api/v1/billing/usage": () => json(404, { code: "not_found" }),
    });
    start("", "/profile");
    await waitFor(() => expect(screen.getByText("Not linked")).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: "Link LINE" })).toBeNull();
  });
});
