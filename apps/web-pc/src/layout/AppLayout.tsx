import { App, Badge, Button, Menu, Spin, Typography } from "antd";
import { useEffect, useState } from "react";
import { Link, Outlet, useLocation } from "react-router-dom";

import { useIdentity, useMyTenants } from "../auth/session";
import { pendingPayment, usePaymentOrders } from "../billing/payments";
import { ErrorText } from "../components/ErrorText";
import { demoDashboardsEnabled } from "../config";
import { useT, type MessageKey } from "../i18n";
import { anyConfirmPending } from "../ocr/confirmAfterLogin";
import { BellBadge } from "../notifications/BellBadge";
import { useReportAccess } from "../reports/common";
import { canManageTemplates } from "../templates/common";
import { can } from "../tenants/permissions";
import { TenantSwitcher } from "../tenants/TenantSwitcher";
import { useTenantChoice } from "../tenants/useCurrentTenant";
import { useTenant } from "../tenants/useTenant";
import { Icon, type IconName } from "./icons";
import { ImpersonationBanner } from "./ImpersonationBanner";
import { LanguageSwitch } from "./LanguageSwitch";
import { LogoutButton } from "./LogoutButton";

export interface MenuItem {
  key: string;
  path: string;
  label: MessageKey;
}

/** The pages, in menu order (FR-SYS-094, A4). */
export const MENU: MenuItem[] = [
  { key: "home", path: "/", label: "nav.home" },
  { key: "upload", path: "/upload", label: "nav.upload" },
  { key: "verify", path: "/verify", label: "nav.verify" },
  { key: "library", path: "/library", label: "nav.library" },
  { key: "reviews", path: "/reviews", label: "nav.reviews" },
  { key: "reportView", path: "/report-view", label: "nav.reportView" },
  { key: "reviewSettings", path: "/review-settings", label: "nav.reviewSettings" },
  { key: "org", path: "/org", label: "nav.org" },
  { key: "roles", path: "/roles", label: "nav.roles" },
  { key: "templates", path: "/templates", label: "nav.templates" },
  { key: "reports", path: "/reports", label: "nav.reports" },
  { key: "dataSources", path: "/data-sources", label: "nav.dataSources" },
  { key: "plans", path: "/plans", label: "nav.plans" },
  { key: "orders", path: "/orders", label: "payments.orders" },
  { key: "notifications", path: "/notifications", label: "nav.notifications" },
  { key: "profile", path: "/profile", label: "nav.profile" },
];

/** The mock-data demo dashboards, right after Home while the switch is on (FR-SYS-201). */
export const DEMO_MENU: MenuItem[] = [
  { key: "demoOverview", path: "/dashboard", label: "nav.demoOverview" },
  { key: "demoExpense", path: "/dashboard/expense", label: "nav.demoExpense" },
  { key: "demoSales", path: "/dashboard/sales", label: "nav.demoSales" },
];

/** MENU with the demo dashboards inserted when the switch is on. */
export function menuItems(): MenuItem[] {
  return demoDashboardsEnabled() ? [MENU[0]!, ...DEMO_MENU, ...MENU.slice(1)] : MENU;
}

/** The menu item whose path is the longest prefix of the address ("/dashboard/sales" is
 * Sales, not Overview). */
function matchMenu(pathname: string): MenuItem | undefined {
  return menuItems()
    .filter((m) => m.path !== "/" && (pathname === m.path || pathname.startsWith(`${m.path}/`)))
    .sort((a, b) => b.path.length - a.path.length)[0];
}

export function selected(pathname: string): string {
  // a document detail is opened from the library, so the library stays selected (prototype)
  if (pathname.startsWith("/documents/")) return "library";
  return matchMenu(pathname)?.key ?? "home";
}

/** The company behind SaiFlow, linked from the sidebar footer (FR-SYS-135). */
export const AIBABA_URL = "https://www.aibaba.asia/";

/** The only pages a guest may use (FR-SYS-090). */
const GUEST_MENU = new Set(["home", "upload", "verify"]);

/** Menu keys under the "workspace" heading; the rest sit under "organization & settings". */
const WORKSPACE = new Set(["home", "demoOverview", "demoExpense", "demoSales", "upload", "verify", "library", "reviews", "reportView"]);

const ICONS: Record<string, IconName> = {
  home: "home",
  demoOverview: "spark",
  demoExpense: "cart",
  demoSales: "store",
  upload: "upload",
  verify: "verify",
  library: "library",
  reviews: "review",
  reviewSettings: "settings",
  org: "org",
  roles: "users",
  templates: "file",
  reportView: "chart",
  reports: "report",
  dataSources: "file",
  plans: "plan",
  notifications: "bell",
  profile: "user",
};

/** The colour of each menu item's icon chip (FR-SYS-132): neighbouring items differ. */
const TONES: Record<string, string> = {
  home: "blue",
  demoOverview: "indigo",
  demoExpense: "amber",
  demoSales: "emerald",
  upload: "cyan",
  verify: "amber",
  library: "emerald",
  reviews: "violet",
  reportView: "rose",
  reviewSettings: "cyan",
  org: "indigo",
  roles: "violet",
  templates: "amber",
  reports: "rose",
  dataSources: "indigo",
  plans: "emerald",
  notifications: "amber",
  profile: "teal",
};

/** The topbar title of a page: its menu item, or "Document detail"; none for unknown paths. */
export function pageTitle(pathname: string): MessageKey | null {
  if (pathname === "/") return "nav.home";
  if (pathname.startsWith("/documents/")) return "layout.documentDetail";
  if (pathname === "/data") return "nav.library";
  return matchMenu(pathname)?.label ?? null;
}

/** Up to two letters of the display name for the avatar (decorative). */
function initials(name: string): string {
  const words = name.trim().split(/\s+/).filter(Boolean);
  const letters = words.length > 1 ? [words[0]!, words[1]!].map((w) => Array.from(w)[0]) : Array.from(words[0] ?? "").slice(0, 2);
  return letters.join("").toUpperCase();
}

/** Keep the tenant list in the tenant store and show its one-off notice (AC-096-03). */
function useTenantsLoader(userId: number | null | undefined) {
  const tenants = useMyTenants(!!userId);
  const bindUser = useTenantChoice((s) => s.bindUser);
  const setTenants = useTenantChoice((s) => s.setTenants);
  const notice = useTenantChoice((s) => s.notice);
  const clearNotice = useTenantChoice((s) => s.clearNotice);
  const { message } = App.useApp();
  const t = useT();
  useEffect(() => {
    if (!userId || !tenants.data) return;
    bindUser(userId);
    // a guest's confirm continues after login in the personal tenant (AC-FR-SYS-129-14)
    if (anyConfirmPending()) useTenantChoice.setState({ id: null });
    setTenants(tenants.data);
  }, [userId, tenants.data, bindUser, setTenants]);
  useEffect(() => {
    if (!notice) return;
    void message.warning(t(notice));
    clearNotice();
  }, [notice, clearNotice, message, t]);
  return tenants;
}

export function AppLayout() {
  const t = useT();
  const location = useLocation();
  const [collapsed, setCollapsed] = useState(() => {
    try { return localStorage.getItem("saiflow.pc.nav.collapsed") === "true"; }
    catch { return false; }
  });
  const toggleNavigation = () => setCollapsed((before) => {
    const next = !before;
    try { localStorage.setItem("saiflow.pc.nav.collapsed", String(next)); } catch { /* storage may be blocked */ }
    return next;
  });
  const me = useIdentity();
  const guest = me.data?.kind === "guest";
  const tenants = useTenantsLoader(guest ? null : me.data?.user_id);
  const tenantsLoaded = useTenantChoice((s) => s.tenants) !== null;
  const loaded = guest || tenantsLoaded;
  const { tenant } = useTenant();
  const orders = usePaymentOrders();
  const pendingCount = orders.isSuccess ? orders.data?.filter(pendingPayment).length ?? 0 : 0;
  const { access: reports } = useReportAccess();
  // Roles only in an organization, for those holding role management; Reviews for holders
  // of a review permission; Review settings for the owner (FR-SYS-094).
  const org = tenant?.kind === "organization";
  const hidden = [
    ...(can(tenant, "plan_apply") ? [] : ["orders"]),
    ...(can(tenant, "upload_ocr") ? [] : ["upload"]),
    ...(can(tenant, "verify_own") || can(tenant, "verify_others") ? [] : ["verify"]),
    ...(org && can(tenant, "role_manage") ? [] : ["roles"]),
    ...(org && (can(tenant, "review_l1") || can(tenant, "review_l2")) ? [] : ["reviews"]),
    ...(org && tenant.is_owner ? [] : ["reviewSettings"]),
    // Templates for the personal account and template_manage holders (FR-SYS-140)
    ...(canManageTemplates(tenant) ? [] : ["templates"]),
    // On a Starter+ plan: View reports for report_view holders, Manage reports for
    // report_manage holders; the owner holds both (FR-SYS-141, FR-SYS-159)
    ...(reports.view ? [] : ["reportView"]),
    ...(reports.manage ? [] : ["reports", "dataSources"]),
  ];
  // The same items, order and permission filter as before; only grouped under two headings.
  const item = (m: MenuItem) => ({
    key: m.key,
    label: (
      <Link to={m.path} className="pc-nav-link" aria-label={t(m.label)} title={collapsed ? t(m.label) : undefined}>
        <span className={`pc-nav-icon pc-nav-icon--${TONES[m.key] ?? "blue"}`} aria-hidden="true">
          <Icon name={ICONS[m.key] ?? "file"} />
        </span>
        <span className="pc-nav-label">{t(m.label)}</span>
        {m.key === "orders" && pendingCount > 0 && <Badge count={pendingCount} title={t("payments.pendingCount", { n: pendingCount })} />}
      </Link>
    ),
  });
  const visible = menuItems().filter((m) => !hidden.includes(m.key) && (!guest || GUEST_MENU.has(m.key)));
  const items = [
    { type: "group" as const, key: "g-work", label: t("layout.navWorkspace"), children: visible.filter((m) => WORKSPACE.has(m.key)).map(item) },
    { type: "group" as const, key: "g-manage", label: t("layout.navManage"), children: visible.filter((m) => !WORKSPACE.has(m.key)).map(item) },
  ].filter((g) => g.children.length > 0);
  const title = pageTitle(location.pathname);
  const name = me.data?.display_name ?? "";
  return (
    <div className={`pc-shell${collapsed ? " pc-shell--collapsed" : ""}`}>
      <aside className="pc-sidebar">
        <div className="pc-sidebar__lockup">
          <img className="pc-sidebar__mark" src={`${import.meta.env.BASE_URL}saiflow.svg`} alt="" width={34} height={34} />
          <span className="pc-sidebar__product">
            <strong>{t("app.title")}</strong>
            <small>{t("layout.productSubtitle")}</small>
          </span>
        </div>
        <nav id="pc-main-navigation" className="pc-sidebar__nav" aria-label={t("layout.mainNav")}>
          <Menu theme="dark" mode="inline" selectedKeys={[selected(location.pathname)]} items={items} />
        </nav>
        <div className="pc-sidebar__footer">
          <p className="pc-sidebar__provider">{t("layout.provider")}</p>
          <a
            className="pc-company-link"
            href={AIBABA_URL}
            target="_blank"
            rel="noopener noreferrer"
            aria-label={t("layout.companyLink")}
          >
            <span className="pc-company-link__mark">AIbaba</span>
            <Icon name="arrow" className="pc-company-link__arrow" />
          </a>
          <p className="pc-sidebar__micro">{t("layout.companyTagline")}</p>
        </div>
      </aside>
      <div className="pc-workspace">
        {me.data?.impersonated && <ImpersonationBanner name={name || `#${me.data.user_id}`} />}
        <header className="pc-topbar">
          <Button
            type="text"
            className="pc-nav-toggle"
            aria-label={t(collapsed ? "layout.expandNav" : "layout.collapseNav")}
            title={t(collapsed ? "layout.expandNav" : "layout.collapseNav")}
            aria-expanded={!collapsed}
            aria-controls="pc-main-navigation"
            icon={<Icon name={collapsed ? "chevron" : "back"} />}
            onClick={toggleNavigation}
          />
          <nav className="pc-breadcrumb" aria-label={t("layout.breadcrumb")}>
            <span className="pc-breadcrumb__root">{t("app.title")}</span>
            {title && (
              <>
                <Icon name="chevron" className="pc-breadcrumb__sep" />
                <strong className="pc-breadcrumb__page" aria-current="page">
                  {t(title)}
                </strong>
              </>
            )}
          </nav>
          {guest ? (
            <div className="pc-topbar__tools">
              <LanguageSwitch />
              <span className="pc-topbar__divider" aria-hidden="true" />
              <Link to={`/login?next=${encodeURIComponent(location.pathname + location.search)}`}>{t("layout.login")}</Link>
            </div>
          ) : (
          <div className="pc-topbar__tools">
            <TenantSwitcher />
            <span className="pc-topbar__divider" aria-hidden="true" />
            <LanguageSwitch />
            <BellBadge />
            <span className="pc-topbar__divider" aria-hidden="true" />
            <span className="pc-topbar__user">
              {name && (
                <span className="pc-avatar" aria-hidden="true">
                  {initials(name)}
                </span>
              )}
              <Typography.Text strong className="pc-topbar__name">
                {me.data?.display_name}
              </Typography.Text>
            </span>
            <LogoutButton />
          </div>
          )}
        </header>
        <main className="pc-content">
          {tenants.isError && !loaded ? <ErrorText error={tenants.error} /> : loaded ? <Outlet /> : <Spin />}
          <footer className="pc-footnote">
            <span>
              <Icon name="info" />
              {t("layout.timeNote")}
            </span>
            <span>{t("layout.footer")}</span>
          </footer>
        </main>
      </div>
    </div>
  );
}
