import { Table } from "antd";
import { Link } from "react-router-dom";

import { useT, type MessageKey } from "../i18n";
import { useLanguage } from "../stores/language";
import type { CurrentTenant } from "../tenants/useCurrentTenant";
import { useOverview, type Latest, type Owed } from "./api";
import { DocumentsCard } from "./components/DocumentsCard";
import { AgingBar, Empty, FigureCard, Panel, Ranking } from "./components/parts";
import { TrendChart } from "./components/TrendChart";
import { DashboardFrame, monthsIn, useOpenList, usePeriod } from "./DashboardFrame";
import { formatAmount, formatBaht, formatDate } from "./format";
import { useDashboards, useDrill } from "./store";

/** Sales, expense, balance and what is still owed (FR-REPORT-034). */
export function OverviewDashboard({ tenant, canExport }: { tenant: CurrentTenant; canExport: boolean }) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const id = tenant.tenant_id;
  const period = usePeriod();
  const query = useOverview(id, period);
  const open = useOpenList(id);
  const drill = useDrill(id, "overview");
  const toggleDrill = useDashboards((s) => s.toggleDrill);
  return (
    <DashboardFrame view="overview" tenant={tenant} query={query}>
      {(d) => {
        const cutoff = t("dash.asOf", { date: formatDate(d.cutoff, lang) });
        const owed = (view: "sales" | "expense", title: string, value: Owed) => (
          <Panel title={title} span={6} extra={<span className="pc-panel__sub">{cutoff}</span>} note={t("dash.note.owed")}>
            <strong className="pc-dash-big num">{formatBaht(value.amount)}</strong>
            <AgingBar title={title} owed={value} onSelect={(bucket) => open(view, { kind: "aging", bucket })} />
          </Panel>
        );
        return (
          <div className="pc-dash-grid">
            <div className="pc-dash-figure"><FigureCard label={t("dash.sales")} figure={d.sales} icon="store" tone="blue" growthIsGood /></div>
            <div className="pc-dash-figure"><FigureCard label={t("dash.expense")} figure={d.expense} icon="cart" tone="amber" /></div>
            <div className="pc-dash-figure"><FigureCard label={t("dash.balance")} figure={d.balance} icon="chart" tone="cyan" growthIsGood /></div>
            <Panel title={t("dash.balanceTrend")} span={8} extra={<span className="pc-panel__sub">{t("dash.beforeVat")}</span>} note={t("dash.note.balance")}>
              <TrendChart
                title={t("dash.balanceTrend")}
                trend={d.trend}
                band={monthsIn(d.trend.year, period)}
                selected={drill?.kind === "month" && drill.year === d.trend.year ? drill.month - 1 : null}
                onPick={(i) => toggleDrill(id, "overview", { kind: "month", year: d.trend.year, month: i + 1 })}
              />
            </Panel>
            <Panel title={t("dash.vat")} span={4}>
              <dl className="pc-dash-list">
                <div><dt>{t("dash.vatOutput")}</dt><dd className="num">{formatBaht(d.vat_output)}</dd></div>
                <div><dt>{t("dash.vatInput")}</dt><dd className="num">{formatBaht(d.vat_input)}</dd></div>
                <div className="is-total"><dt>{t("dash.vatNet")}<small>{t("dash.vatNetHint")}</small></dt><dd className="num">{formatBaht(d.vat_net)}</dd></div>
              </dl>
              <h3 className="pc-dash-h3">{t("dash.counted")}</h3>
              <dl className="pc-dash-list">
                <div><dt>{t("dash.invoices")}</dt><dd className="num">{d.invoices.toLocaleString("en-US")}</dd></div>
                <div><dt>{t("dash.receipts")}</dt><dd className="num">{d.receipts.toLocaleString("en-US")}</dd></div>
              </dl>
            </Panel>
            {drill && <DocumentsCard tenant={id} view="overview" period={period} canExport={canExport} />}
            {owed("sales", t("dash.receivable"), d.receivable)}
            {owed("expense", t("dash.payable"), d.payable)}
            <Panel title={t("dash.topCustomers", { n: 3 })} span={6}>
              <Ranking title={t("dash.topCustomers", { n: 3 })} rows={d.top_customers} empty={t("dash.noDocuments")} onSelect={(r) => open("sales", { kind: "counterparty", id: r.counterparty, name: r.name })} />
            </Panel>
            <Panel title={t("dash.topSuppliers", { n: 3 })} span={6}>
              <Ranking title={t("dash.topSuppliers", { n: 3 })} rows={d.top_suppliers} empty={t("dash.noDocuments")} onSelect={(r) => open("expense", { kind: "counterparty", id: r.counterparty, name: r.name })} />
            </Panel>
            <Panel title={t("dash.latest")} span={12}>
              {d.latest.length ? (
                <Table<Latest>
                  rowKey="job_id"
                  size="middle"
                  pagination={false}
                  dataSource={d.latest}
                  scroll={{ x: 720 }}
                  columns={[
                    { key: "no", title: t("dash.col.docNo"), render: (_, r) => <Link className="num" to={`/documents/${r.job_id}`}>{r.doc_no ?? t("dash.noNumber")}</Link> },
                    { key: "type", title: t("dash.col.type"), render: (_, r) => t(`dash.type.${r.doc_type}` as MessageKey) },
                    { key: "direction", title: t("dash.col.direction"), render: (_, r) => t(`dash.direction.${r.direction}` as MessageKey) },
                    { key: "party", title: t("dash.col.party"), ellipsis: true, render: (_, r) => r.counterparty_name ?? "–" },
                    { key: "date", title: t("dash.col.date"), render: (_, r) => <span className="num">{r.doc_date ? formatDate(r.doc_date, lang) : "–"}</span> },
                    { key: "total", title: t("dash.col.total"), align: "right", render: (_, r) => <span className="num">{r.total_amount ? formatAmount(r.total_amount) : "–"}</span> },
                  ]}
                />
              ) : <Empty text={t("dash.nothingYet")} />}
            </Panel>
          </div>
        );
      }}
    </DashboardFrame>
  );
}
