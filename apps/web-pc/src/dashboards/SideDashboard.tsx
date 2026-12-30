import { Button, Table } from "antd";
import { Link } from "react-router-dom";

import { useT } from "../i18n";
import { useLanguage } from "../stores/language";
import type { CurrentTenant } from "../tenants/useCurrentTenant";
import { useExpense, useSales, type Expense, type Row, type Sales } from "./api";
import { DocumentsCard } from "./components/DocumentsCard";
import { AgingBar, Empty, FigureCard, Panel, Ranking, Tile } from "./components/parts";
import { TrendChart } from "./components/TrendChart";
import { DashboardFrame, monthsIn, usePeriod } from "./DashboardFrame";
import { formatAmount, formatBaht, formatDate } from "./format";
import { useDashboards, useDrill, type Drill } from "./store";

type Props = { tenant: CurrentTenant; canExport: boolean };

/** Expense (FR-REPORT-035) or Sales (FR-REPORT-036): the same layout over one direction. */
function SideDashboard({ view, data, tenant, canExport }: Props & ({ view: "expense"; data: Expense } | { view: "sales"; data: Sales })) {
  const t = useT();
  const lang = useLanguage((s) => s.lang);
  const id = tenant.tenant_id;
  const period = usePeriod();
  const drill = useDrill(id, view);
  const toggle = useDashboards((s) => s.toggleDrill);
  const pick = (d: Drill) => toggle(id, view, d);
  const sales = view === "sales";
  const party = drill?.kind === "counterparty" ? drill.id : null;
  const trendTitle = t(sales ? "dash.salesTrend" : "dash.expenseTrend");
  const rankTitle = sales ? t("dash.topCustomers", { n: 10 }) : t("dash.topSuppliers", { n: 5 });
  const owedTitle = t(sales ? "dash.receivable" : "dash.payable");
  const cutoff = <span className="pc-panel__sub">{t("dash.asOf", { date: formatDate(data.cutoff, lang) })}</span>;
  return (
    <div className="pc-dash-grid">
      <div className="pc-dash-figure"><FigureCard label={t(sales ? "dash.sales" : "dash.expense")} figure={data.amount} icon={sales ? "store" : "cart"} tone={sales ? "blue" : "amber"} growthIsGood={sales} /></div>
      <div className="pc-dash-tiles">
        <Tile label={t("dash.col.documents")} value={data.documents.toLocaleString("en-US")} sub={t("dash.previousDocuments", { n: data.previous_documents })} />
        <Tile label={owedTitle} value={formatBaht(data.owed.amount)} sub={t("dash.asOf", { date: formatDate(data.cutoff, lang) })} />
        <Tile label={t(sales ? "dash.vatOutput" : "dash.vatInput")} value={formatBaht(data.vat)} />
        <Tile label={t(sales ? "dash.discountGiven" : "dash.discountReceived")} value={formatBaht(data.discount)} />
      </div>
      <Panel title={trendTitle} span={7} extra={<span className="pc-panel__sub">{t("dash.beforeVat")}</span>}>
        <TrendChart
          title={trendTitle}
          trend={data.trend}
          band={monthsIn(data.trend.year, period)}
          selected={drill?.kind === "month" && drill.year === data.trend.year ? drill.month - 1 : null}
          onPick={(i) => pick({ kind: "month", year: data.trend.year, month: i + 1 })}
        />
      </Panel>
      <Panel
        title={rankTitle}
        span={5}
        extra={<span className="pc-panel__sub">{t("dash.beforeVat")}</span>}
        note={data.top1_share_pct !== null && data.top3_share_pct !== null ? t(sales ? "dash.sharesSales" : "dash.sharesExpense", { one: data.top1_share_pct, three: data.top3_share_pct }) : undefined}
      >
        <Ranking title={rankTitle} rows={data.ranking} selected={party} empty={t("dash.noDocuments")} onSelect={(r) => pick({ kind: "counterparty", id: r.counterparty, name: r.name })} />
      </Panel>
      <Panel title={t(sales ? "dash.receivableAging" : "dash.payableAging")} span={5} extra={cutoff} note={t("dash.note.owed")}>
        <AgingBar title={t(sales ? "dash.receivableAging" : "dash.payableAging")} owed={data.owed} selected={drill?.kind === "aging" ? drill.bucket : null} onSelect={(bucket) => pick({ kind: "aging", bucket })} />
      </Panel>
      {view === "expense" ? (
        <>
          <Panel
            title={t("dash.dueSoon")}
            span={7}
            extra={data.due_soon.length > 0 && <Button type="link" size="small" onClick={() => pick({ kind: "dueSoon" })}>{t("dash.showList")}</Button>}
          >
            {data.due_soon.length ? (
              <Table<Row>
                rowKey="job_id"
                size="small"
                pagination={data.due_soon.length > 6 ? { pageSize: 6, showSizeChanger: false } : false}
                dataSource={data.due_soon}
                columns={[
                  { key: "due", title: t("dash.col.due"), render: (_, r) => <span className="num">{r.due_date ? formatDate(r.due_date, lang) : "–"}</span> },
                  { key: "party", title: t("dash.col.supplier"), ellipsis: true, render: (_, r) => <span title={r.counterparty_name}>{r.counterparty_name}</span> },
                  { key: "no", title: t("dash.col.docNo"), render: (_, r) => <Link className="num" to={`/documents/${r.job_id}`}>{r.doc_no}</Link> },
                  { key: "owed", title: t("dash.col.unpaid"), align: "right", render: (_, r) => <span className="num">{formatAmount(r.owed_at_cutoff)}</span> },
                ]}
              />
            ) : <Empty text={t("dash.nothingDue")} />}
          </Panel>
          {data.discount_ranking.length > 0 && (
            <Panel title={t("dash.discountBySupplier")} span={12}>
              <Ranking title={t("dash.discountBySupplier")} rows={data.discount_ranking} selected={party} empty="" onSelect={(r) => pick({ kind: "counterparty", id: r.counterparty, name: r.name })} />
            </Panel>
          )}
        </>
      ) : (
        <>
          <Panel title={t("dash.overdueCustomers")} span={7} extra={cutoff}>
            <Ranking title={t("dash.overdueCustomers")} rows={data.overdue} selected={drill?.kind === "overdue" ? drill.id : null} empty={t("dash.nothingOverdue")} onSelect={(r) => pick({ kind: "overdue", id: r.counterparty, name: r.name })} />
          </Panel>
          <Panel title={t("dash.bySalesman")} span={12} extra={<span className="pc-panel__sub">{t("dash.beforeVat")}</span>}>
            <Ranking
              title={t("dash.bySalesman")}
              rows={data.salesmen.map((s) => ({ counterparty: s.salesman ?? "", name: s.salesman ?? t("dash.notStated"), documents: s.documents, amount: s.amount, share_pct: null }))}
              selected={drill?.kind === "salesman" ? (drill.name ?? "") : null}
              empty={t("dash.noDocuments")}
              onSelect={(r) => pick({ kind: "salesman", name: r.counterparty || null })}
            />
          </Panel>
        </>
      )}
      {data.duplicate_groups > 0 && (
        <p className="pc-dash-span-12 pc-dash-dup">
          {t("dash.duplicateNote", { groups: data.duplicate_groups, scans: data.duplicate_scans })}{" "}
          <Button type="link" size="small" onClick={() => pick({ kind: "duplicates" })}>{t("dash.showList")}</Button>
        </p>
      )}
      <DocumentsCard tenant={id} view={view} period={period} canExport={canExport} />
    </div>
  );
}

export function ExpenseDashboard(p: Props) {
  const query = useExpense(p.tenant.tenant_id, usePeriod());
  return <DashboardFrame view="expense" tenant={p.tenant} query={query}>{(data) => <SideDashboard {...p} view="expense" data={data} />}</DashboardFrame>;
}

export function SalesDashboard(p: Props) {
  const query = useSales(p.tenant.tenant_id, usePeriod());
  return <DashboardFrame view="sales" tenant={p.tenant} query={query}>{(data) => <SideDashboard {...p} view="sales" data={data} />}</DashboardFrame>;
}
