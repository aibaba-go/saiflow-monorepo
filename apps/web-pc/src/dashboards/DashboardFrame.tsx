import { Alert, Button, Result, Spin } from "antd";
import type { UseQueryResult } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";
import { Link, useNavigate } from "react-router-dom";

import { ErrorText } from "../components/ErrorText";
import { Page } from "../components/Page";
import { useT, type MessageKey } from "../i18n";
import { useOrg } from "../orgs/orgData";
import { useReportAccess } from "../reports/common";
import type { CurrentTenant } from "../tenants/useCurrentTenant";
import { useTenant } from "../tenants/useTenant";
import { AttentionPanel } from "./components/AttentionPanel";
import { PeriodBar } from "./components/PeriodBar";
import { bangkokToday } from "./dates";
import { defaultPreset, resolvePeriod, type Period } from "./period";
import { useDashboards, type Drill, type View } from "./store";
import "./dashboards.css";

export const PATHS: Record<View, string> = {
  overview: "/dashboard",
  expense: "/dashboard/expense",
  sales: "/dashboard/sales",
};

/** Opened in the personal account: say what to do instead of "not found". */
function ForOrganizations() {
  const t = useT();
  const { tenants, setTenant } = useTenant();
  const organizations = tenants.filter((x) => x.kind === "organization");
  return (
    <Result
      status="info"
      title={t("dash.orgOnly")}
      subTitle={t(organizations.length ? "dash.orgChoose" : "dash.orgNone")}
      extra={
        organizations.length
          ? organizations.map((o) => <Button key={o.tenant_id} type="primary" onClick={() => setTenant(o.tenant_id)}>{o.name}</Button>)
          : <Link to="/org/apply"><Button type="primary">{t("dash.orgApply")}</Button></Link>
      }
    />
  );
}

/** Only for those who may see the dashboards (FR-REPORT-024); for anyone else the address does
 * not exist. A tenant switch remounts the page, so nothing of the other one stays. */
export function DashboardGate({ children }: { children: (tenant: CurrentTenant, canExport: boolean) => ReactNode }) {
  const t = useT();
  const { tenant } = useTenant();
  const { access, loading, error, retry } = useReportAccess();
  if (tenant?.kind === "personal") return <ForOrganizations />;
  if (loading) return <Spin />;
  if (error) return <div className="pc-dash-error"><ErrorText error={error} /><Button onClick={() => void retry()}>{t("common.retry")}</Button></div>;
  if (!tenant || !access.view) return <Result status="404" title={t("common.notFound")} />;
  return <div key={tenant.tenant_id}>{children(tenant, access.export)}</div>;
}

/** The period all three pages share. */
export function usePeriod(): Period {
  const [today] = useState(() => bangkokToday());
  const preset = useDashboards((s) => s.preset) ?? defaultPreset(today);
  return resolvePeriod(preset, today);
}

/** Show the documents of a figure on another dashboard. */
export function useOpenList(tenant: number) {
  const navigate = useNavigate();
  const setDrill = useDashboards((s) => s.setDrill);
  return (view: View, drill: Drill) => {
    setDrill(tenant, view, drill);
    navigate(PATHS[view], { state: { toList: true } });
  };
}

/** Months of a year (0-based) that the period touches. */
export function monthsIn(year: number, p: Period): number[] {
  return Array.from({ length: 12 }, (_, i) => i).filter((i) => {
    const month = `${year}-${String(i + 1).padStart(2, "0")}`;
    return p.from.slice(0, 7) <= month && month <= p.to.slice(0, 7);
  });
}

/** Without its own tax ID the organization has no sales and no expense (FR-SYS-211). */
function NoTaxId({ tenant }: { tenant: CurrentTenant }) {
  const t = useT();
  const org = useOrg(tenant.tenant_id);
  if (!org.data || org.data.tax_id) return null;
  return (
    <Alert
      type="warning"
      showIcon
      message={t("dash.noTaxId")}
      description={t(tenant.is_owner ? "dash.noTaxIdOwner" : "dash.noTaxIdMember")}
      action={tenant.is_owner && <Link to="/org"><Button type="primary">{t("dash.addTaxId")}</Button></Link>}
    />
  );
}

export function DashboardFrame<D>({ view, tenant, query, children }: {
  view: View;
  tenant: CurrentTenant;
  query: UseQueryResult<D>;
  children: (data: D) => ReactNode;
}) {
  const t = useT();
  const [today] = useState(() => bangkokToday());
  const preset = useDashboards((s) => s.preset) ?? defaultPreset(today);
  const setPreset = useDashboards((s) => s.setPreset);
  return (
    <Page name={`dashboard-${view}`} title={t(`nav.${view}` as MessageKey)} description={t(`dash.desc.${view}` as MessageKey)} extra={<AttentionPanel tenant={tenant} />}>
      <div className="pc-dash">
        <PeriodBar preset={preset} today={today} onPreset={setPreset} />
        <NoTaxId tenant={tenant} />
        {query.isError ? (
          <div className="pc-dash-error"><ErrorText error={query.error} /><Button onClick={() => void query.refetch()}>{t("common.retry")}</Button></div>
        ) : query.data ? (
          <div className={query.isPlaceholderData ? "pc-dash-stale" : undefined} aria-busy={query.isPlaceholderData}>{children(query.data)}</div>
        ) : <Spin />}
        <footer className="pc-dash-footer">
          <p>{t("dash.note.scanned")}</p>
          <p>{t("dash.note.credit")}</p>
        </footer>
      </div>
    </Page>
  );
}
